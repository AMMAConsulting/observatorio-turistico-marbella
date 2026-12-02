"""Ferrocarril en Málaga -> data/ferrocarril.json (pestaña «Tren»)

Fuentes, todas públicas y sin CORS (por eso se descargan aquí y no en el
navegador):

1. CNMC Data (catalogodatos.cnmc.es, CKAN). Trimestral / mensual, el más vivo.
   - ds_24406_1 «Indicadores trimestrales del transporte ferroviario de
     viajeros»: corredor Madrid-Málaga/Granada por operador (viajeros, plazas,
     plazas-km, viajeros-km, tren-km) e ingresos por venta de billetes del
     corredor. Desde 2016T1. También los demás corredores de AV para comparar.
   - ds_24410_1 «Indicador del precio medio mensual por trayecto»: precio medio
     Madrid-Málaga por operador desde nov-2022.

2. Ministerio de Transportes, «Estadísticas del sector empresarial ferroviario»
   (series históricas anuales en Excel, con datos de Renfe y Adif):
   - 2.1.3 viajeros por relación origen-destino (Madrid-Málaga desde 1993)
   - 2.1.5 viajeros de Larga Distancia + AV por municipio (Málaga)
   - 2.2.1.6 viajeros de Media Distancia por municipio (Málaga)
   - 2.2.2.3 viajeros de Cercanías por municipio (ranking: solo los ~30 primeros
     de cada año, de ahí los huecos)
   - 2.2.2.5 viajeros de Cercanías por núcleo (Málaga desde 2009)
   Los enlaces se leen de la página del Ministerio; si cambia, se prueban las
   URL conocidas.

3. Renfe Data: viajeros subidos y bajados por estación y franja de media hora
   en el núcleo de Cercanías Málaga, un día tipo de 2018 (único año publicado).

Adif no publica viajeros por estación como datos abiertos: lo que hay de Adif
llega a través de las series del Ministerio.

Si una fuente falla se conserva su bloque del JSON anterior: nunca se escribe
un fichero peor que el vigente.

Uso:  python scripts/fetch_ferrocarril.py [data/ferrocarril.json]
Requiere: pip install openpyxl
"""
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request

import openpyxl

OUT = sys.argv[1] if len(sys.argv) > 1 else "data/ferrocarril.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept-Language": "es-ES,es;q=0.9"}
CNMC = "https://catalogodatos.cnmc.es"
MITMA_PAGINA = ("https://www.transportes.gob.es/transporte-terrestre/estadistica-estudios/"
                "informacion-estadistica/estadisticas-del-sector-empresarial-ferroviario-"
                "operacion-estadistica-8259-del-plan-estadistico-nacional-2021-2024")
MITMA_CDN = ("https://cdn.transportes.gob.es/portal-web-transportes/transporte-terrestre/"
             "estadisticas_estudios_informes/estadisticas/sector_empresarial_ferroviario-2021-2024/")
MITMA_FICHEROS = {
    "od": "2.1.3.-evolucion-principales-relaciones-o-d.xlsx",
    "ld_municipios": "2.1.5.-viajeros-por-principales-municipios.xlsx",
    "md_municipios": "2.2.1.6.-viajeros-md-por-municipios.xlsx",
    "cerc_municipios": "2.2.2.3.-viajeros-cercanias-por-municipios.xlsx",
    "cerc_nucleos": "2.2.2.5.-viajeros-cercanias-por-nucleos-red-de-cercanias.xlsx",
}
RENFE_2018 = ("https://data.renfe.com/dataset/1fc09777-130a-4011-8b08-9be2724af6b1/resource/"
              "fa0beb56-a2ca-42ea-9b47-c48fee224a18/download/malaga_viajeros_por_franja_csv.csv")
CORREDOR = "Madrid-Málaga/Granada"
OPERADORES = ["Renfe Viajeros", "Iryo", "OUIGO"]
MUNICIPIOS_CERC = ["Málaga", "Torremolinos", "Benalmádena", "Fuengirola", "Cártama",
                   "Alhaurín de la Torre", "Álora"]

sys.stdout.reconfigure(encoding="utf-8")


def get(url, intentos=4):
    for i in range(intentos):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404 or i == intentos - 1:
                raise
        except Exception:
            if i == intentos - 1:
                raise
        time.sleep(5 * (i + 1))


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def num(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


# ── 1. CNMC ────────────────────────────────────────────────────────────────
def cnmc_csv(dataset):
    meta = json.loads(get(f"{CNMC}/api/3/action/package_show?id={dataset}"))["result"]
    res = [r for r in meta["resources"] if r.get("format", "").upper() == "CSV"]
    # El «dump» del datastore (separado por comas) va primero; el fichero
    # descargable puede venir con otro separador.
    for r in sorted(res, key=lambda r: "datastore/dump" not in r["url"]):
        try:
            texto = get(r["url"]).decode("utf-8-sig")
            cab = texto.splitlines()[0] if texto else ""
            sep = ";" if cab.count(";") > cab.count(",") else ","
            filas = list(csv.DictReader(io.StringIO(texto), delimiter=sep))
            if filas and ("trimestre" in filas[0] or "mes" in filas[0]):
                return filas, meta.get("metadata_modified", "")[:10]
            print("  CNMC: columnas inesperadas en", r["url"], list(filas[0])[:6] if filas else "vacío")
        except Exception as e:  # noqa: BLE001
            print("  CNMC: falla", r["url"], e)
    raise RuntimeError(f"CNMC {dataset}: sin CSV legible")


def cnmc():
    filas, modif = cnmc_csv("ds_24406_1")
    filas = [f for f in filas if f["tipo_de_producto"] == "LD AV"]
    trims = sorted({f["trimestre"] for f in filas if f["corredor"] == CORREDOR})
    corr = {"trimestres": trims, "operadores": {}, "ingresos": [], "modificado": modif}
    idx = {(f["corredor"], f["empresa"], f["trimestre"]): f for f in filas}
    campos = {"viajeros": "viajeros", "plazas": "plazas_ofertadas", "viajeros_km": "viajeros_km",
              "plazas_km": "plazas_km_ofertadas", "tren_km": "tren_km"}
    for op in OPERADORES:
        serie = {k: [] for k in campos}
        for t in trims:
            f = idx.get((CORREDOR, op, t))
            for k, col in campos.items():
                serie[k].append(num(f[col]) if f else None)
        if any(v for v in serie["viajeros"]):
            corr["operadores"][op] = serie
    corr["ingresos"] = [num(idx[(CORREDOR, "Total", t)]["ingresos_por_venta_de_billetes"])
                        if (CORREDOR, "Total", t) in idx else None for t in trims]
    # Comparación con los demás corredores: viajeros de todos los operadores.
    otros = {}
    for f in filas:
        if f["corredor"] in ("Total", "Resto") or f["empresa"] == "Total":
            continue
        v = num(f["viajeros"])
        if v is None:
            continue
        otros.setdefault(f["corredor"], {}).setdefault(f["trimestre"], 0)
        otros[f["corredor"]][f["trimestre"]] += v
    corr["corredores"] = {c: [round(d.get(t)) if d.get(t) is not None else None for t in trims]
                          for c, d in sorted(otros.items())}

    filas, modif = cnmc_csv("ds_24410_1")
    filas = [f for f in filas if f["trayecto"] == "Madrid-Málaga"]
    meses = sorted({f["mes"] for f in filas})
    emp = sorted({f["empresa"] for f in filas}, key=lambda e: (e == "Total", e))
    idx = {(f["empresa"], f["mes"]): num(f["precio"]) for f in filas}
    precio = {"meses": meses, "empresas": {e: [idx.get((e, m)) for m in meses] for e in emp},
              "modificado": modif}
    print(f"  CNMC: corredor {trims[0]}–{trims[-1]}, precio {meses[0]}–{meses[-1]}")
    return corr, precio


# ── 2. Ministerio de Transportes ───────────────────────────────────────────
def enlaces_mitma():
    urls = {k: MITMA_CDN + v for k, v in MITMA_FICHEROS.items()}
    try:
        html = get(MITMA_PAGINA).decode("utf-8", "ignore")
        for k, fichero in MITMA_FICHEROS.items():
            prefijo = re.escape(fichero.split("-")[0])  # «2.2.2.5.»
            m = re.search(r'href="([^"]*/' + prefijo + r'[^"]*\.xlsx)"', html)
            if m:
                urls[k] = m.group(1) if m.group(1).startswith("http") else "https://www.transportes.gob.es" + m.group(1)
    except Exception as e:  # noqa: BLE001
        print("  Ministerio: página no disponible, se usan las URL conocidas:", e)
    return urls


def filas_xlsx(binario):
    ws = openpyxl.load_workbook(io.BytesIO(binario), read_only=True, data_only=True).worksheets[0]
    return [list(r) for r in ws.iter_rows(values_only=True)]


def anio(c):
    if isinstance(c, (int, float)) and 1990 < c < 2100:
        return int(c)
    if isinstance(c, str) and re.fullmatch(r"(19|20)\d\d", c.strip()):
        return int(c)
    return None  # «2013 (incluyen transbordos)» y similares se descartan


def ranking(filas):
    """Tablas «por estaciones/municipios»: pares (nombre, viajeros) por año."""
    i_anios = max(range(min(8, len(filas))), key=lambda i: sum(1 for c in filas[i] if anio(c)))
    out = {}
    for j, c in enumerate(filas[i_anios]):
        a = anio(c)
        if a is None:
            continue
        d = {}
        for r in filas[i_anios + 1:]:
            if j + 1 < len(r) and isinstance(r[j], str) and isinstance(r[j + 1], (int, float)):
                d[norm(r[j])] = r[j + 1]
        out[a] = d
    return out


def serie_ranking(rk, patron):
    pat = re.compile(patron)
    res = {}
    for a, d in sorted(rk.items()):
        v = [x for n, x in d.items() if pat.search(n)]
        res[str(a)] = round(v[0]) if v else None
    return res


def mitma():
    urls = enlaces_mitma()
    out = {"fuentes": urls}
    f = filas_xlsx(get(urls["od"]))
    cab = f[0]
    for r in f:
        if len(r) > 1 and norm(r[0] or "") == "madrid" and norm(r[1] or "") == "malaga":
            out["od_madrid_malaga"] = {str(anio(c)): round(r[j]) for j, c in enumerate(cab)
                                       if anio(c) and isinstance(r[j], (int, float))}
    # Por municipio y no por estación: en 2020 María Zambrano salió del top 30
    # de estaciones de Media Distancia, pero Málaga sí figura entre los municipios.
    out["malaga_ld"] = serie_ranking(ranking(filas_xlsx(get(urls["ld_municipios"]))), r"^malaga$")
    out["malaga_md"] = serie_ranking(ranking(filas_xlsx(get(urls["md_municipios"]))), r"^malaga$")
    rk = ranking(filas_xlsx(get(urls["cerc_municipios"])))
    out["cercanias_municipios"] = {}
    for m in MUNICIPIOS_CERC:
        s = serie_ranking(rk, "^" + re.escape(norm(m)) + "$")
        if any(v for v in s.values()):
            out["cercanias_municipios"][m] = s
    f = filas_xlsx(get(urls["cerc_nucleos"]))
    i_cab, j_nom = next((i, j) for i, r in enumerate(f) for j, c in enumerate(r)
                        if isinstance(c, str) and norm(c) == "nucleos")
    cab = f[i_cab]
    out["cercanias_nucleos"] = {}
    for r in f[i_cab + 1:]:
        if len(r) > j_nom and isinstance(r[j_nom], str):
            # viajeros en miles -> unidades
            out["cercanias_nucleos"][r[j_nom].strip()] = {str(anio(c)): round(r[j] * 1000) for j, c in enumerate(cab)
                                                         if anio(c) and j < len(r) and isinstance(r[j], (int, float))}
    if "Málaga" not in out["cercanias_nucleos"] or "od_madrid_malaga" not in out:
        raise RuntimeError("Ministerio: no aparece Málaga en las tablas")
    out["ultimo_anio"] = max(int(a) for a in out["cercanias_nucleos"]["Málaga"])
    print(f"  Ministerio: series hasta {out['ultimo_anio']}")
    return out


# ── 3. Renfe Data 2018 ─────────────────────────────────────────────────────
NOMBRES = {
    "MALAGA-CENTRO ALAMEDA": "Málaga-Centro Alameda", "MALAGA MARIA ZAMBRANO": "Málaga-María Zambrano",
    "BENALMADENA-ARROYO DE LA MIEL": "Benalmádena-Arroyo de la Miel", "AEROPUERTO": "Aeropuerto",
    "CARTAMA": "Cártama", "ALORA": "Álora", "LOS ALAMOS": "Los Álamos",
}


def renfe2018():
    binario = get(RENFE_2018)
    try:
        texto = binario.decode("utf-8")
    except UnicodeDecodeError:
        texto = binario.decode("cp1252")
    est, fr = {}, {}
    for r in csv.DictReader(io.StringIO(texto), delimiter=";"):
        clave = norm(r["NOMBRE_ESTACION"]).upper()
        n = NOMBRES.get(clave, clave.title())
        sub, baj = int(r["VIAJEROS_SUBIDOS"] or 0), int(r["VIAJEROS_BAJADOS"] or 0)
        e = est.setdefault(n, {"n": n, "subidos": 0, "bajados": 0, "franjas": {}})
        e["subidos"] += sub
        e["bajados"] += baj
        t = r["TRAMO_HORARIO"].strip()
        e["franjas"][t] = e["franjas"].get(t, 0) + sub + baj
        fr[t] = fr.get(t, 0) + sub + baj
    franjas = sorted(fr)
    estaciones = sorted(est.values(), key=lambda e: -(e["subidos"] + e["bajados"]))
    for e in estaciones:
        e["franjas"] = [e["franjas"].get(t, 0) for t in franjas]
    print(f"  Renfe 2018: {len(estaciones)} estaciones, {sum(e['subidos'] for e in estaciones)} subidas")
    return {"franjas": franjas, "total": [fr[t] for t in franjas], "estaciones": estaciones}


def main():
    previo = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            previo = json.load(f)
    datos = dict(previo)
    errores = []
    for nombre, fn in (("cnmc", cnmc), ("mitma", mitma), ("renfe2018", renfe2018)):
        try:
            r = fn()
            if nombre == "cnmc":
                datos["cnmc_corredor"], datos["cnmc_precio"] = r
            else:
                datos[nombre] = r
        except Exception as e:  # noqa: BLE001
            errores.append(f"{nombre}: {e}")
            print("  ERROR", nombre, e, "-> se conserva lo anterior" if nombre in previo or
                  (nombre == "cnmc" and "cnmc_corredor" in previo) else "")
    # Nunca publicar menos que lo vigente.
    for clave in ("cnmc_corredor", "cnmc_precio", "mitma", "renfe2018"):
        if clave not in datos:
            sys.exit(f"Falta el bloque {clave} y no hay versión anterior: no se escribe nada.")
    if "cnmc_corredor" in previo and len(datos["cnmc_corredor"]["trimestres"]) < len(previo["cnmc_corredor"]["trimestres"]):
        sys.exit("La CNMC devuelve menos trimestres que la versión vigente: no se escribe nada.")
    datos["actualizado"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    datos["errores"] = errores
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
    print("Escrito", OUT, "con errores:" if errores else "sin errores", errores or "")


if __name__ == "__main__":
    main()
