# -*- coding: utf-8 -*-

from pathlib import Path
from io import BytesIO
import colorsys
import hashlib
import re
import unicodedata
import warnings

import streamlit as st
import pandas as pd
import geopandas as gpd
import pyogrio
import folium
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D

from shapely.geometry import (
    Point, box, MultiLineString, GeometryCollection,
)
from folium.plugins import Fullscreen

warnings.filterwarnings("ignore")

# ============================================================
# 1. CONFIGURACIÓN
# ============================================================

st.set_page_config(
    page_title="Visor Hidrológico BID",
    page_icon="🌎",
    layout="wide",
    initial_sidebar_state="collapsed",
)

ROOT = Path(__file__).resolve().parent

CARPETAS = {
    "puntos": ROOT / "puntos",
    "rios": ROOT / "rios",
    "rios_subcuencas": ROOT / "rios_subcuencas",
    "subcuencas": ROOT / "subcuencas",
    "sudamerica": ROOT / "sudamerica",
}

PAISES_MAP = {
    "ECUADOR": "Ecuador",
    "PERU": "Perú",
    "BOLIVIA": "Bolivia",
}

PAISES_LISTA = ["Ecuador", "Perú", "Bolivia"]
SIN_PAIS = "Sin país asignado"

COLORES_PAIS = {
    "Ecuador": "#D35400",
    "Perú": "#1F618D",
    "Bolivia": "#148F77",
}

COLORES_CUENCAS = [
    "#7D3C98", "#B03A2E", "#2874A6", "#B9770E",
    "#117864", "#884EA0", "#CA6F1E", "#2E86C1",
]

COLOR_CUENCA_ACTIVA = "#FFC400"
COLOR_BORDE_ACTIVO = "#FFFFFF"
COLOR_RIO_ACTIVO = "#00BFFF"
COLOR_ESTACION_ACTIVA = "#FFD000"

CANDIDATOS_NOMBRE = [
    "ESTACION", "NOMBRE", "NAME", "NOMBREESTACION", "NOMESTACION",
    "NOMEST", "NOM", "STATION", "ESTNOMBRE",
]

CANDIDATOS_CODIGO = [
    "CODIGO", "COD", "CODE", "CODESTACION", "CODIGOESTACION",
    "CODEST", "IDESTACION", "ID", "IDE", "CODIGOEST",
]

CRS_AREA = "EPSG:6933"

# Distancia (grados) estación-borde para considerar que la estación
# está en la salida de la cuenca (~3 km).
TOL_SALIDA = 0.03

# Distancia (grados) para considerar válida una cuenca cercana (~2 km).
TOL_CERCANA = 0.02

# Si la estación está a más de ~5 km del borde, se avisa.
TOL_AVISO_KM = 5.0


# ============================================================
# 2. UTILIDADES
# ============================================================

def normalizar(texto):

    t = unicodedata.normalize("NFKD", str(texto))
    t = "".join(ch for ch in t if not unicodedata.combining(ch))

    return t.upper().strip()


def normalizar_columna(texto):

    return re.sub(r"[^A-Z0-9]", "", normalizar(texto))


def pais_desde_texto(valor):

    n = normalizar(valor)

    for clave, nombre in PAISES_MAP.items():
        if clave in n:
            return nombre

    return None


def buscar_columna(gdf, candidatos):

    geom_col = gdf.geometry.name

    mapa = {
        normalizar_columna(c): c
        for c in gdf.columns
        if c != geom_col
    }

    for cand in candidatos:
        if cand in mapa:
            return mapa[cand]

    return None


def limpiar_valor(valor):

    texto = str(valor).strip()

    if texto == "" or texto.lower() in ("none", "nan", "nat", "<na>"):
        return "S/D"

    return texto


def color_por_indice(i, desplazamiento=0):
    """Color distinto por polígono (espaciado por proporción áurea)."""

    hue = ((i + desplazamiento) * 0.61803398875) % 1.0
    sat = 0.50 + 0.18 * ((i * 7) % 3) / 2
    val = 0.88 - 0.10 * ((i * 5) % 3) / 2

    r, g, b = colorsys.hsv_to_rgb(hue, sat, val)

    return "#{:02X}{:02X}{:02X}".format(
        int(r * 255), int(g * 255), int(b * 255)
    )


def firma(capas):

    return "|".join(f"{n}:{len(g)}" for n, g in capas)


# ============================================================
# 3. LECTURA DE ARCHIVOS
# ============================================================

def buscar_archivos(carpeta):

    if not carpeta.exists():
        return []

    return sorted(
        [
            p for p in carpeta.rglob("*")
            if p.is_file()
            and p.suffix.lower() in (".shp", ".gpkg")
        ],
        key=lambda p: str(p).lower()
    )


@st.cache_resource(show_spinner=False, max_entries=12)
def leer_archivo(ruta, capa, modificacion):

    if capa is None:
        return gpd.read_file(ruta, engine="pyogrio")

    return gpd.read_file(ruta, layer=capa, engine="pyogrio")


@st.cache_resource(show_spinner=False, max_entries=12)
def preparar_archivo(ruta, capa, modificacion, tipo):

    gdf = leer_archivo(ruta, capa, modificacion)

    if gdf.empty:
        return None

    if gdf.crs is None:
        raise ValueError("El archivo no tiene CRS.")

    gdf = gdf[gdf.geometry.notna()]
    gdf = gdf[~gdf.geometry.is_empty]

    if gdf.empty:
        return None

    if gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(epsg=4326)

    tolerancias = {
        "puntos": 0,
        "rios": 0.0002,
        "rios_subcuencas": 0.0001,
        "subcuencas": 0.0004,
        "sudamerica": 0.001,
    }

    tolerancia = tolerancias.get(tipo, 0)

    gdf = gdf.copy()

    if tolerancia > 0:
        try:
            gdf.geometry = gdf.geometry.simplify(
                tolerance=tolerancia,
                preserve_topology=True
            )
        except Exception:
            pass

    geom_col = gdf.geometry.name

    # Puntos y Sudamérica conservan atributos (código, nombre, país).
    # Ríos y subcuencas solo geometría.
    if tipo in ("puntos", "sudamerica"):
        gdf = gdf.copy()
    else:
        gdf = gdf[[geom_col]].copy()

    return gdf.reset_index(drop=True)


def cargar_carpeta(tipo):

    carpeta = CARPETAS[tipo]

    capas = []
    errores = []

    for archivo in buscar_archivos(carpeta):

        try:

            nombre_base = (
                archivo.relative_to(carpeta)
                .with_suffix("")
                .as_posix()
            )

            if archivo.suffix.lower() == ".gpkg":

                listado = pyogrio.list_layers(str(archivo))

                capas_internas = [
                    str(fila[0])
                    for fila in listado
                    if fila[0] is not None
                    and str(fila[1]).lower() != "none"
                ]

            else:
                capas_internas = [None]

            for capa in capas_internas:

                try:

                    gdf = preparar_archivo(
                        str(archivo),
                        capa,
                        archivo.stat().st_mtime,
                        tipo
                    )

                    if gdf is None:
                        continue

                    nombre = nombre_base

                    if capa is not None and len(capas_internas) > 1:
                        nombre = f"{nombre_base} - {capa}"

                    capas.append((nombre, gdf))

                except Exception as e:
                    errores.append(f"{archivo.name} / {capa}: {e}")

        except Exception as e:
            errores.append(f"{archivo.name}: {e}")

    return capas, errores


# ============================================================
# 4. PAÍSES Y ESTACIONES
# ============================================================

def detectar_columna_pais(gdf):

    geom_col = gdf.geometry.name

    for c in gdf.columns:

        if c == geom_col:
            continue

        if pd.api.types.is_numeric_dtype(gdf[c]):
            continue

        try:
            valores = gdf[c].dropna().astype(str).unique()[:3000]
        except Exception:
            continue

        if any(pais_desde_texto(v) for v in valores):
            return c

    return None


@st.cache_resource(show_spinner=False, max_entries=4)
def construir_paises(clave, _capas_sud):
    """Une los polígonos de Ecuador, Perú y Bolivia (uno por país)."""

    partes = []

    for _, gdf in _capas_sud:

        col = detectar_columna_pais(gdf)

        if col is None:
            continue

        paises = gdf[col].map(pais_desde_texto)

        g = gpd.GeoDataFrame(
            {
                "pais": paises.values,
                "geometry": gdf.geometry.values,
            },
            geometry="geometry",
            crs="EPSG:4326",
        )

        g = g[g["pais"].notna()]

        if not g.empty:
            partes.append(g)

    if not partes:
        return gpd.GeoDataFrame(
            {"pais": [], "geometry": []},
            geometry="geometry",
            crs="EPSG:4326",
        )

    todo = gpd.GeoDataFrame(
        pd.concat(partes, ignore_index=True),
        geometry="geometry",
        crs="EPSG:4326",
    )

    try:
        todo["geometry"] = todo.geometry.buffer(0)
    except Exception:
        pass

    todo = todo.dissolve(by="pais", as_index=False)

    # Conservar únicamente el componente continental principal de cada país.
    # Esto excluye Galápagos y otros polígonos insulares separados del continente.
    geometria_principal = []

    for geom in todo.geometry:
        if geom is None or geom.is_empty:
            geometria_principal.append(geom)
            continue

        if geom.geom_type == "Polygon":
            geometria_principal.append(geom)
            continue

        partes = [
            parte for parte in getattr(geom, "geoms", [])
            if parte.geom_type == "Polygon" and not parte.is_empty
        ]

        if partes:
            geometria_principal.append(max(partes, key=lambda parte: parte.area))
        else:
            geometria_principal.append(geom)

    todo = todo.copy()
    todo.geometry = geometria_principal

    return todo


def asignar_pais(geom, paises_gdf):

    if paises_gdf is None or paises_gdf.empty:
        return SIN_PAIS

    for _, fila in paises_gdf.iterrows():
        if fila.geometry.covers(geom):
            return fila["pais"]

    distancias = paises_gdf.geometry.distance(geom)
    idx = distancias.idxmin()

    # ~11 km de tolerancia para estaciones en el borde.
    if float(distancias.loc[idx]) <= 0.1:
        return paises_gdf.loc[idx, "pais"]

    return SIN_PAIS


@st.cache_resource(show_spinner=False, max_entries=4)
def construir_estaciones(clave, _capas_puntos, _paises):
    """Lista de estaciones con país, código y nombre."""

    estaciones = []

    for nombre_capa, gdf in _capas_puntos:

        col_nombre = buscar_columna(gdf, CANDIDATOS_NOMBRE)
        col_codigo = buscar_columna(gdf, CANDIDATOS_CODIGO)

        otras = [
            c for c in gdf.columns
            if c != gdf.geometry.name
            and c != col_codigo
        ]

        if col_nombre is None and otras:
            col_nombre = otras[0]

        for i in range(len(gdf)):

            geom = gdf.geometry.iloc[i]

            if geom.geom_type != "Point":
                continue

            nombre = (
                limpiar_valor(gdf[col_nombre].iloc[i])
                if col_nombre is not None
                else f"Estación {i + 1}"
            )

            codigo = (
                limpiar_valor(gdf[col_codigo].iloc[i])
                if col_codigo is not None
                else "S/D"
            )

            estaciones.append(
                {
                    "clave": f"{nombre_capa}#{i}",
                    "capa": nombre_capa,
                    "nombre": nombre,
                    "codigo": codigo,
                    "pais": asignar_pais(geom, _paises),
                    "lat": float(geom.y),
                    "lon": float(geom.x),
                }
            )

    return estaciones


# ============================================================
# 5. ASOCIAR ESTACIÓN -> SUBCUENCA
# ============================================================

def nombre_corto(nombre_capa):
    """'carpeta/BID_033 - capa' -> 'BID_033'."""

    return nombre_capa.split("/")[-1].split(" - ")[0]


def clave_codigo(texto):

    return re.sub(r"[^A-Z0-9]", "", normalizar(texto))


def coincide_codigo(codigo, nombre_capa):
    """True si el código corresponde al nombre del archivo/capa
    (BID_033 <-> BID_033)."""

    c = clave_codigo(codigo)

    if not c or c == "SD":
        return False

    s = clave_codigo(nombre_corto(nombre_capa))

    if c == s:
        return True

    # Código completo dentro del nombre, sin pegarse a otros dígitos
    # (evita que BID_03 coincida con BID_033).
    completo = clave_codigo(nombre_capa)

    if re.search(rf"(?<![0-9]){re.escape(c)}(?![0-9])", completo):
        return True

    # Mismo prefijo y mismo número (BID_33 <-> BID_033).
    pc = re.match(r"^([A-Z]*)(\d+)$", c)
    ps = re.match(r"^([A-Z]*)(\d+)$", s)

    if pc and ps and pc.group(1) == ps.group(1):
        return int(pc.group(2)) == int(ps.group(2))

    return False


def cargar_archivos_por_codigo(tipo, codigo, es_rio=False):
    # Carga el archivo/capa asociado al código seleccionado, sin excluir países.
    # Esto permite buscar y cargar también las cuencas y ríos de Bolivia.
    carpeta = CARPETAS[tipo]
    capas = []
    errores_locales = []

    if not carpeta.exists() or not codigo or clave_codigo(codigo) == "SD":
        return capas, errores_locales

    for archivo in buscar_archivos(carpeta):
        try:
            nombre_base = archivo.relative_to(carpeta).with_suffix("").as_posix()
            nombre_comp = base_nombre_rio(nombre_base) if es_rio else nombre_base

            if archivo.suffix.lower() == ".gpkg":
                listado = pyogrio.list_layers(str(archivo))
                candidatas = []
                for fila in listado:
                    nombre_capa = fila[0]
                    tipo_geom = str(fila[1]).lower()
                    if nombre_capa is None or tipo_geom == "none":
                        continue
                    ref_capa = base_nombre_rio(str(nombre_capa)) if es_rio else str(nombre_capa)
                    if coincide_codigo(codigo, nombre_comp) or coincide_codigo(codigo, ref_capa):
                        candidatas.append(str(nombre_capa))
            else:
                candidatas = [None] if coincide_codigo(codigo, nombre_comp) else []

            for capa in candidatas:
                gdf = preparar_archivo(
                    str(archivo), capa, archivo.stat().st_mtime, tipo
                )
                if gdf is None:
                    continue
                nombre = nombre_base if capa is None else f"{nombre_base} - {capa}"
                capas.append((nombre, gdf))

        except Exception as exc:
            errores_locales.append(f"{archivo.name}: {exc}")

    return capas, errores_locales


def distancia_borde(geom, punto):

    try:
        return float(geom.boundary.distance(punto))
    except Exception:
        return float("inf")


def elegir_en_capa(gdf, punto):
    """Dentro de una capa, elige el polígono cuya salida está
    más cerca de la estación."""

    if len(gdf) == 1:
        idx = gdf.index[0]
        return int(idx), distancia_borde(gdf.geometry.loc[idx], punto)

    mejor = None
    mejor_d = float("inf")

    for idx in gdf.index:

        d = distancia_borde(gdf.geometry.loc[idx], punto)

        if d < mejor_d:
            mejor_d = d
            mejor = int(idx)

    return mejor, mejor_d


def buscar_cuenca_estacion(est, capas_subcuencas):
    """Devuelve ((nombre_capa, indice), metodo, dist_borde_grados)."""

    punto = Point(est["lon"], est["lat"])

    # ---- 1. Por código de estación (método exacto) ----
    coincidencias = [
        (nombre, gdf)
        for nombre, gdf in capas_subcuencas
        if coincide_codigo(est["codigo"], nombre)
    ]

    if coincidencias:

        mejor = None

        for nombre, gdf in coincidencias:

            idx, d = elegir_en_capa(gdf, punto)

            if mejor is None or d < mejor[2]:
                mejor = (nombre, idx, d)

        return (
            (mejor[0], mejor[1]),
            "Por código de estación",
            mejor[2],
        )

    # ---- 2. Estación en la salida (borde) de la cuenca ----
    mejor = None

    for nombre, gdf in capas_subcuencas:

        try:

            posiciones = gdf.sindex.query(
                punto.buffer(TOL_SALIDA)
            )

            for pos in posiciones:

                geom = gdf.geometry.iloc[pos]
                d = distancia_borde(geom, punto)

                if d <= TOL_SALIDA and (
                    mejor is None or d < mejor[2]
                ):
                    mejor = (nombre, int(gdf.index[pos]), d)

        except Exception:
            continue

    if mejor is not None:
        return (
            (mejor[0], mejor[1]),
            "Estación en la salida de la cuenca",
            mejor[2],
        )

    # ---- 3. Polígono más pequeño que contiene la estación ----
    candidatas = []

    for nombre, gdf in capas_subcuencas:

        try:

            mascara = gdf.geometry.covers(punto)

            for idx in gdf.index[mascara]:

                geom = gdf.geometry.loc[idx]

                candidatas.append(
                    (geom.area, nombre, int(idx), distancia_borde(geom, punto))
                )

        except Exception:
            continue

    if candidatas:

        candidatas.sort(key=lambda x: x[0])

        return (
            (candidatas[0][1], candidatas[0][2]),
            "Polígono más pequeño que contiene la estación",
            candidatas[0][3],
        )

    # ---- 4. Cuenca más cercana ----
    mejor = None

    for nombre, gdf in capas_subcuencas:

        try:

            distancias = gdf.geometry.distance(punto)

            idx = distancias.idxmin()
            d = float(distancias.loc[idx])

            if mejor is None or d < mejor[2]:
                mejor = (nombre, int(idx), d)

        except Exception:
            continue

    if mejor is not None and mejor[2] <= TOL_CERCANA:
        return (
            (mejor[0], mejor[1]),
            "Cuenca más cercana",
            mejor[2],
        )

    return None, "Sin cuenca asociada", None


def obtener_poligono(seleccion, capas_subcuencas):

    if seleccion is None:
        return None

    nombre_buscado, indice_buscado = seleccion

    for nombre, gdf in capas_subcuencas:

        if nombre == nombre_buscado:

            if indice_buscado in gdf.index:
                return gdf.geometry.loc[indice_buscado]

    return None


def unir_poligonos(gdf):
    """Une todos los polígonos de una capa en una sola geometría
    (la cuenca completa cuando el archivo viene partido en varios)."""

    try:
        geoms = gdf.geometry.buffer(0)
    except Exception:
        geoms = gdf.geometry

    try:
        return geoms.union_all()
    except AttributeError:
        return geoms.unary_union


def calcular_area_km2(poligono):

    try:
        serie = gpd.GeoSeries([poligono], crs="EPSG:4326")
        return float(serie.to_crs(CRS_AREA).area.iloc[0]) / 1_000_000
    except Exception:
        return None


# ============================================================
# 5b. RÍO QUE CORRESPONDE A LA CUENCA (carpeta rios_subcuencas)
# ============================================================

def base_nombre_rio(nombre_capa):
    """'ALT_001_RIO' -> 'ALT_001' (quita el sufijo _RIO / _RIOS)."""

    n = nombre_corto(nombre_capa)

    return re.sub(r"[\s_\-\.]*RIOS?$", "", n, flags=re.IGNORECASE)


def buscar_rio_de_cuenca(cuenca, est, capas_rios_sub):
    """Devuelve la lista de (nombre_capa, gdf) de la carpeta
    rios_subcuencas que corresponde a la cuenca (o a la estación)."""

    referencias = []

    if cuenca is not None:
        referencias.append(nombre_corto(cuenca[0]))

    referencias.append(est["codigo"])

    for ref in referencias:

        encontrados = [
            (nombre, gdf)
            for nombre, gdf in capas_rios_sub
            if coincide_codigo(ref, base_nombre_rio(nombre))
        ]

        if encontrados:
            return encontrados, ref

    return [], None


def rios_generales_recortados(poligono, capas_rios):
    """Respaldo: ríos de la carpeta 'rios' recortados a la cuenca."""

    resultado = []

    if poligono is None:
        return resultado

    for nombre, gdf in capas_rios:

        try:

            posiciones = gdf.sindex.query(
                poligono,
                predicate="intersects"
            )

            if len(posiciones) == 0:
                continue

            sel = gdf.iloc[posiciones].copy()

            sel.geometry = sel.geometry.intersection(poligono)

            sel = sel[~sel.geometry.is_empty]

            if sel.empty:
                continue

            resultado.append(
                sel[[sel.geometry.name]].to_json(drop_id=True)
            )

        except Exception:
            continue

    return resultado


def extension_general(capas):

    limites = []

    for _, gdf in capas:

        if not gdf.empty:

            try:
                limites.append(gdf.total_bounds)
            except Exception:
                pass

    if not limites:
        return None

    xmin = min(b[0] for b in limites)
    ymin = min(b[1] for b in limites)
    xmax = max(b[2] for b in limites)
    ymax = max(b[3] for b in limites)

    return xmin, ymin, xmax, ymax



# ============================================================
# 5c. RÍO POR UBICACIÓN (respaldo cuando el nombre no coincide)
# ============================================================

@st.cache_resource(show_spinner=False, max_entries=60)
def _leer_rios_bbox(ruta, capa, modificacion, bbox_4326):
    """Lee solo las líneas de un archivo que caen dentro del bbox (WGS84)."""

    if capa is None:
        info = pyogrio.read_info(ruta)
    else:
        info = pyogrio.read_info(ruta, layer=capa)

    crs = info.get("crs")

    if not crs:
        return None

    caja = gpd.GeoSeries([box(*bbox_4326)], crs="EPSG:4326").to_crs(crs)
    bbox = tuple(float(v) for v in caja.total_bounds)

    if capa is None:
        gdf = gpd.read_file(ruta, bbox=bbox, engine="pyogrio")
    else:
        gdf = gpd.read_file(ruta, layer=capa, bbox=bbox, engine="pyogrio")

    if gdf.empty:
        return None

    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]

    if gdf.empty:
        return None

    if gdf.crs is None:
        gdf = gdf.set_crs(crs)

    gdf = gdf.to_crs(epsg=4326)

    try:
        gdf.geometry = gdf.geometry.simplify(0.0001, preserve_topology=True)
    except Exception:
        pass

    return gdf[[gdf.geometry.name]].reset_index(drop=True)



def solo_lineas(geom):
    """Deja únicamente las líneas de una geometría (descarta puntos sueltos
    que aparecen al recortar)."""

    if geom is None or geom.is_empty:
        return GeometryCollection()

    if geom.geom_type == "LineString":
        return geom

    if geom.geom_type == "MultiLineString":
        return geom

    if hasattr(geom, "geoms"):
        lineas = []

        for g in geom.geoms:
            g2 = solo_lineas(g)

            if g2.is_empty:
                continue

            if g2.geom_type == "LineString":
                lineas.append(g2)
            elif g2.geom_type == "MultiLineString":
                lineas.extend(g2.geoms)

        return MultiLineString(lineas) if lineas else GeometryCollection()

    return GeometryCollection()


def recortar_rios_a_cuenca(capas, poligono, margen=0.02):
    """Conserva solo la parte de cada río que cae dentro de la cuenca
    seleccionada. Los ríos que no tocan la cuenca se descartan."""

    if poligono is None:
        return capas

    try:
        area = poligono.buffer(margen)
    except Exception:
        return capas

    resultado = []

    for nombre, gdf in capas:

        try:
            posiciones = gdf.sindex.query(area, predicate="intersects")

            if len(posiciones) == 0:
                continue

            sel = gdf.iloc[posiciones].copy()
            sel.geometry = sel.geometry.intersection(area).apply(solo_lineas)
            sel = sel[~sel.geometry.is_empty]

            if sel.empty:
                continue

            resultado.append((nombre, sel.reset_index(drop=True)))

        except Exception:
            continue

    return resultado


def rios_por_ubicacion(poligono, est):
    """Busca los ríos que pasan por la cuenca (o junto a la estación),
    leyendo solo la zona necesaria de 'rios_subcuencas' y, si no hay,
    de 'rios'. Devuelve (lista_de_capas, descripcion_del_metodo)."""

    if poligono is not None:
        xmin, ymin, xmax, ymax = poligono.bounds
        area = poligono.buffer(0.002)
    else:
        m = 0.15
        xmin, ymin = est["lon"] - m, est["lat"] - m
        xmax, ymax = est["lon"] + m, est["lat"] + m
        area = None

    bbox = tuple(round(float(v), 5) for v in (xmin, ymin, xmax, ymax))

    for tipo, etiqueta in (
        ("rios_subcuencas", "Por ubicación (carpeta rios_subcuencas)"),
        ("rios", "Por ubicación (carpeta rios, recortado a la cuenca)"),
    ):
        encontrados = []

        for archivo in buscar_archivos(CARPETAS[tipo]):

            try:
                nombre_base = (
                    archivo.relative_to(CARPETAS[tipo])
                    .with_suffix("").as_posix()
                )

                if archivo.suffix.lower() == ".gpkg":
                    capas_int = [
                        str(f[0]) for f in pyogrio.list_layers(str(archivo))
                        if f[0] is not None and str(f[1]).lower() != "none"
                    ]
                else:
                    capas_int = [None]

                for capa in capas_int:

                    gdf = _leer_rios_bbox(
                        str(archivo), capa, archivo.stat().st_mtime, bbox
                    )

                    if gdf is None:
                        continue

                    if area is not None:
                        gdf = gdf[gdf.geometry.intersects(area)].copy()

                        if gdf.empty:
                            continue

                        gdf.geometry = gdf.geometry.intersection(area).apply(solo_lineas)
                        gdf = gdf[~gdf.geometry.is_empty]

                    if gdf.empty:
                        continue

                    nombre = nombre_base if capa is None else f"{nombre_base} - {capa}"
                    encontrados.append((nombre, gdf.reset_index(drop=True)))

            except Exception:
                continue

        if encontrados:
            return encontrados, etiqueta

    return [], "Sin río encontrado"


# ============================================================
# 6. MAPA GENERAL ESTÁTICO (IMAGEN)
# ============================================================

@st.cache_data(show_spinner=False, max_entries=1)
def mapa_estatico(clave, _paises, _capas_sub, _capas_rios, _estaciones):
    """Mapa ejecutivo: cuencas coloreadas de Ecuador, Perú y Bolivia, y estaciones."""
    fig, ax = plt.subplots(figsize=(12, 10), facecolor="#F7FAFC")
    ax.set_facecolor("#F2F6F8")

    # Unir los territorios de Ecuador, Perú y Bolivia para representar
    # las cuencas y los ríos de los tres países.
    area_habilitada = None
    if _paises is not None and not _paises.empty:
        paises_habilitados = _paises[
            _paises["pais"].isin(PAISES_LISTA)
        ]
        if not paises_habilitados.empty:
            try:
                area_habilitada = paises_habilitados.geometry.union_all()
            except Exception:
                area_habilitada = paises_habilitados.geometry.unary_union

    # Cada polígono de cuenca recibe un color pastel distinto y consistente.
    indice_color = 0
    if area_habilitada is not None:
        for _, gdf in _capas_sub:
            if gdf is None or gdf.empty:
                continue
            try:
                capa = gdf
                if capa.crs is None:
                    capa = capa.set_crs("EPSG:4326")
                elif capa.crs.to_string() != "EPSG:4326":
                    capa = capa.to_crs("EPSG:4326")
                geometrias = capa.geometry[
                    capa.geometry.notna() & ~capa.geometry.is_empty
                ]
                for geometria in geometrias:
                    try:
                        recortada = geometria.intersection(area_habilitada)
                        if recortada is None or recortada.is_empty:
                            continue
                        # Tonalidades suaves para una cartografía limpia.
                        tono = (indice_color * 0.61803398875) % 1.0
                        r, g, b = colorsys.hsv_to_rgb(tono, 0.30, 0.98)
                        color = (r, g, b)
                        gpd.GeoSeries([recortada], crs="EPSG:4326").plot(
                            ax=ax,
                            facecolor=color,
                            edgecolor="#536575",
                            linewidth=0.42,
                            alpha=0.78,
                            zorder=2,
                        )
                        indice_color += 1
                    except Exception:
                        continue
            except Exception:
                continue

    # Ríos solo en Ecuador y Perú.
    if area_habilitada is not None:
        for _, gdf in _capas_rios:
            if gdf is None or gdf.empty:
                continue
            try:
                capa = gdf
                if capa.crs is None:
                    capa = capa.set_crs("EPSG:4326")
                elif capa.crs.to_string() != "EPSG:4326":
                    capa = capa.to_crs("EPSG:4326")
                geometrias = capa.geometry[
                    capa.geometry.notna() & ~capa.geometry.is_empty
                ]
                recortadas = geometrias.intersection(area_habilitada)
                recortadas = recortadas[
                    recortadas.notna() & ~recortadas.is_empty
                ]
                if not recortadas.empty:
                    gpd.GeoSeries(recortadas, crs="EPSG:4326").plot(
                        ax=ax, color="#168AAD", linewidth=0.38,
                        alpha=0.78, zorder=3,
                    )
            except Exception:
                continue

    # Contornos nacionales por encima de las cuencas.
    if _paises is not None and not _paises.empty:
        for _, fila in _paises.iterrows():
            try:
                color_pais = COLORES_PAIS.get(fila["pais"], "#34495E")
                gpd.GeoSeries([fila.geometry], crs="EPSG:4326").plot(
                    ax=ax, facecolor="none", edgecolor=color_pais,
                    linewidth=1.65, zorder=5,
                )
                punto = fila.geometry.representative_point()
                ax.annotate(
                    fila["pais"].upper(), (punto.x, punto.y),
                    ha="center", va="center", fontsize=9,
                    fontweight="bold", color="#243746", zorder=7,
                    bbox={"boxstyle": "round,pad=0.25", "fc": "white",
                          "ec": "none", "alpha": 0.78},
                )
            except Exception:
                pass

        xmin, ymin, xmax, ymax = _paises.total_bounds
        mx = max((xmax - xmin) * 0.035, 0.25)
        my = max((ymax - ymin) * 0.035, 0.25)
        ax.set_xlim(xmin - mx, xmax + mx)
        ax.set_ylim(ymin - my, ymax + my)

    # Todas las estaciones: colores por país, borde blanco y buena visibilidad.
    if _estaciones:
        for pais in PAISES_LISTA:
            grupo = [e for e in _estaciones if e["pais"] == pais]
            if not grupo:
                continue
            ax.scatter(
                [e["lon"] for e in grupo], [e["lat"] for e in grupo],
                s=27, c=COLORES_PAIS[pais], edgecolors="white",
                linewidths=0.85, alpha=0.98, zorder=8, label=f"Estaciones {pais}",
            )
        sin_pais = [e for e in _estaciones if e["pais"] == SIN_PAIS]
        if sin_pais:
            ax.scatter(
                [e["lon"] for e in sin_pais], [e["lat"] for e in sin_pais],
                s=25, c="#424949", edgecolors="white", linewidths=0.8,
                zorder=8, label="Estaciones sin país asignado",
            )

    ax.set_aspect("equal", adjustable="box")
    ax.grid(True, color="#CBD5DC", linewidth=0.45, linestyle=":", alpha=0.75)
    ax.tick_params(labelsize=8, colors="#52616B")
    ax.set_xlabel("Longitud", fontsize=9, color="#34495E", labelpad=8)
    ax.set_ylabel("Latitud", fontsize=9, color="#34495E", labelpad=8)
    ax.set_title(
        "MAPA GENERAL DE CUENCAS Y ESTACIONES HIDROLÓGICAS\n"
        "Ecuador · Perú · Bolivia | Cuencas y red hidrográfica de los tres países",
        fontsize=13, fontweight="bold", color="#18324A", pad=16,
    )

    leyenda = [
        Patch(facecolor="#DCEAF3", edgecolor="#536575", label="Cuencas (color individual)"),
        Line2D([0], [0], color="#168AAD", linewidth=1.5, label="Red hidrográfica"),
        Patch(facecolor="none", edgecolor=COLORES_PAIS["Ecuador"], linewidth=1.8, label="Límite Ecuador"),
        Patch(facecolor="none", edgecolor=COLORES_PAIS["Perú"], linewidth=1.8, label="Límite Perú"),
        Patch(facecolor="none", edgecolor=COLORES_PAIS["Bolivia"], linewidth=1.8, label="Límite Bolivia"),
    ]
    # Añadir categorías de estaciones a la leyenda.
    for pais in PAISES_LISTA:
        leyenda.append(Line2D(
            [0], [0], marker="o", linestyle="none", markersize=6,
            markerfacecolor=COLORES_PAIS[pais], markeredgecolor="white",
            label=f"Estaciones {pais}",
        ))
    if any(e["pais"] == SIN_PAIS for e in (_estaciones or [])):
        leyenda.append(Line2D(
            [0], [0], marker="o", linestyle="none", markersize=6,
            markerfacecolor="#424949", markeredgecolor="white",
            label="Estaciones sin país asignado",
        ))
    ax.legend(
        handles=leyenda, loc="lower left", fontsize=7.5,
        frameon=True, framealpha=0.96, facecolor="white",
        edgecolor="#D5DEE5", ncol=2,
    )

    for spine in ax.spines.values():
        spine.set_color("#B8C7D1")
        spine.set_linewidth(0.8)
    fig.tight_layout(pad=1.4)
    buffer = BytesIO()
    fig.savefig(
        buffer, format="png", dpi=160, bbox_inches="tight",
        facecolor=fig.get_facecolor(),
    )
    plt.close(fig)
    return buffer.getvalue()



# ============================================================
# INVENTARIO OFICIAL DE ESTACIONES (TABLA ENTREGADA)
# ============================================================

ESTACIONES_CSV = r'''
codigo,nombre,latitud,longitud,tipo,pais
ECU_001,"SARDINAS AJ QUIJOS",-0.36972,-77.80194,Ad_ECU,Ecuador
ECU_002,"QUIJOS EN BAEZA",-0.459093,-77.897102,Ad_ECU,Ecuador
ECU_003,"MAYO AJ QDA.ZUMBAYACU",-4.868889,-79.084722,Ad_ECU,Ecuador
ECU_004,"NAPO AJ PAYAMINO",-0.539314,-77.028222,Ad_ECU,Ecuador
ECU_005,"ZAMORA AJ BOMBOIZA",-3.413472,-78.481989,Ad_ECU,Ecuador
ECU_006,"YACUAMBI AJ ZAMORA",-3.9125,-78.848333,Ad_ECU,Ecuador
ECU_007,"MISAHUALLI EN COTUNDO",-0.841111,-77.796944,Ad_ECU,Ecuador
ECU_008,"PAYAMINO AJ NAPO",-0.442778,-77.008056,Ad_ECU,Ecuador
ECU_009,"SANTIAGO EN BATALLON SANTIAGO",-3.051111,-78.013056,Ad_ECU,Ecuador
ALT_001,"Coca Jusante",-0.44688,-76.83,Altimetria,Ecuador
ALT_002,"Pompeya Montante",-0.45366,-76.65345,Altimetria,Ecuador
ALT_003,"Progersso",-0.57968,-75.90918,Altimetria,Ecuador
ALT_004,"Puerto Alfaro",-0.8491,-75.48332,Altimetria,Ecuador
ALT_005,"Amahuacá",-10.24466,-71.03308,Altimetria,Peru
ALT_006,"Parque Nacional do Purus",-10.02395,-70.94394,Altimetria,Peru
ALT_007,"Puerto Estirón de Marcos",-9.94948,-70.91702,Altimetria,Peru
ALT_008,"Puerto Estirón de Marcos Jusante",-9.83779,-70.85503,Altimetria,Peru
ALT_009,"Omaguas",-4.11884,-73.32361,Altimetria,Peru
ALT_010,"Iquitos Jusante",-3.55536,-73.09476,Altimetria,Peru
ALT_011,"San Jose de Cochiquinas",-3.84309,-71.53274,Altimetria,Peru
ALT_012,"Curaray 2",-2.26934,-74.36065,Altimetria,Peru
ALT_013,"Curaray",-2.0162,-74.8729,Altimetria,Peru
ALT_014,"Urbina Jusante",-1.90128,-74.99891,Altimetria,Peru
ALT_015,"Huallaga",-8.78669,-76.16425,Altimetria,Peru
ALT_016,"Colombia Jusante",-12.53543,-68.93937,Altimetria,Peru
ALT_017,"Puerto Pardo",-12.47297,-68.72328,Altimetria,Peru
ALT_018,"Lagarto Jusante",-12.6985,-69.78104,Altimetria,Peru
ALT_019,"Puerto Maldonado",-12.60274,-69.07765,Altimetria,Peru
ALT_020,"Imacita Jusante",-4.90951,-78.32355,Altimetria,Peru
ALT_021,"Marañon",-4.49933,-77.43308,Altimetria,Peru
ALT_022,"Punta Arenas",-4.93965,-75.48144,Altimetria,Peru
ALT_023,"San Pedro",-4.74621,-74.9874,Altimetria,Peru
ALT_024,"San Roque",-4.47197,-74.59037,Altimetria,Peru
ALT_025,"Shapajilla Montante",-4.64896,-74.28804,Altimetria,Peru
ALT_026,"Milanowski",-12.94759,-69.68781,Altimetria,Peru
ALT_027,"Mazan Montante",-3.42785,-73.18137,Altimetria,Peru
ALT_028,"Copal Urco",-2.43886,-73.83198,Altimetria,Peru
ALT_029,"Tempestad",-1.2918,-74.8652,Altimetria,Peru
ALT_030,"Torres Causana Montante",-1.03268,-75.08921,Altimetria,Peru
ALT_031,"San Antonio",-4.44939,-74.11928,Altimetria,Peru
ALT_032,"Pumayacu",-4.1241,-74.41348,Altimetria,Peru
ALT_033,"Belém",-3.74879,-74.48717,Altimetria,Peru
ALT_034,"Isla Jardín Jusante",-10.5434,-73.9733,Altimetria,Peru
ALT_035,"Santoa Jusante",-6.12639,-75.04269,Altimetria,Peru
ALT_036,"Flor de Punga Jusante",-5.37655,-74.12649,Altimetria,Peru
ALT_037,"Puerto de Lxiamas Jusante",-13.32,-67.32,Altimetria,Bolivia
ALT_038,"Guarayos",-12.65,-66.97,Altimetria,Bolivia
ALT_039,"Cachuela Esperanza Montante",-10.72,-65.75,Altimetria,Bolivia
ALT_040,"Cachuela Esperanza Jusante",-10.42,-65.42,Altimetria,Bolivia
ALT_041,"Cotoca Montante",-11.31,-66.31,Altimetria,Bolivia
ALT_042,"Bella Briza Jusante",-11.36,-66.33,Altimetria,Bolivia
ALT_043,"Blanco Montante Foz",-12.57,-64.17,Altimetria,Bolivia
ALT_044,"Puero Misiones",-16.87,-65.08,Altimetria,Bolivia
ALT_045,"Nueva Esperanza",-15.87,-64.68,Altimetria,Bolivia
ALT_046,"Candelaria",-12.22,-68.29,Altimetria,Bolivia
ALT_047,"Carmen",-11.68,-67.83,Altimetria,Bolivia
ALT_048,"Ballivián",-11.61,-67.71,Altimetria,Bolivia
ALT_049,"Florencia",-11.54,-67.38,Altimetria,Bolivia
ALT_050,"Deseada",-11.34,-67.06,Altimetria,Bolivia
ALT_051,"Miraflores",-11.09,-66.39,Altimetria,Bolivia
ALT_052,"Agua Dulce Montante",-11.02,-66.24,Altimetria,Bolivia
ALT_053,"Navidad",-13.11,-65.21,Altimetria,Bolivia
ALT_054,"Boca Chaparé",-15.96,-64.72,Altimetria,Bolivia
ALT_055,"Bella Vista Montante",-13.28,-63.67,Altimetria,Bolivia
AMR_001,"ENAPU",-3.727819,-73.239601,Amaru,Peru
AMR_002,"Tamshiyacu",-4.001709,-73.159895,Amaru,Peru
AMR_003,"Timicurillo",-3.501811,-73.045456,Amaru,Peru
AMR_004,"Santa Clotilde",-2.489292,-73.678925,Amaru,Peru
AMR_005,"Bellavista",-3.474146,-73.059731,Amaru,Peru
AMR_006,"Nauta",-4.511004,-73.578937,Amaru,Peru
AMR_007,"San Regis",-4.513938,-73.905644,Amaru,Peru
AMR_008,"San Lorenzo",-4.831632,-76.55593,Amaru,Peru
AMR_009,"Borja",-4.470169,-77.548684,Amaru,Peru
AMR_010,"Lagunas",-5.219177,-75.667979,Amaru,Peru
AMR_011,"Genaro Herrera",-4.919542,-73.68515,Amaru,Peru
AMR_012,"Requena",-5.066229,-73.851199,Amaru,Peru
AMR_013,"Flor de Punga",-5.407577,-74.145662,Amaru,Peru
AMR_014,"Contamana",-7.350525,-75.006147,Amaru,Peru
AMR_015,"Puerto Almendra",-3.82746,-73.377611,Amaru,Peru
AMR_016,"Santa Maria de Nanay",-3.88913,-73.696797,Amaru,Peru
AMR_017,"Angamos",-5.151092,-72.875589,Amaru,Peru
AMR_018,"Puerto Alegria",-4.1149528,-70.0539556,Amaru,Peru
BID_001,"Chilca",-13.223,-72.343,BID,Peru
BID_002,"Intihuatana Km105",-13.185,-72.524,BID,Peru
BID_003,"Paucartambo",-13.318,-71.597,BID,Peru
BID_004,"Pisac",-13.422,-71.855,BID,Peru
BID_005,"Puente Cunyac",-13.562,-72.575,BID,Peru
BID_006,"Sallca",-14.169,-71.233,BID,Peru
BID_007,"Santa Rosa Chapimarca",-13.992,-73.175,BID,Peru
BID_008,"Balsas",-6.845,-78.03,BID,Peru
BID_009,"Cacao",-5.884,-78.963,BID,Peru
BID_010,"Chotano Lajas",-6.56,-78.741,BID,Peru
BID_011,"Corral Quemado",-5.751,-78.693,BID,Peru
BID_012,"Crisnejas",-7.464,-78.113,BID,Peru
BID_013,"Cumba",-5.944,-78.661,BID,Peru
BID_014,"Huallape",-5.451,-78.697,BID,Peru
BID_015,"Jesus Tunel",-7.22,-78.412,BID,Peru
BID_016,"Llaucano Corellama",-6.687,-78.518,BID,Peru
BID_017,"Los Naranjos",-5.751,-78.428,BID,Peru
BID_018,"Mashcon",-7.165,-78.478,BID,Peru
BID_019,"Namora Bocatoma",-7.243,-78.295,BID,Peru
BID_020,"Rio Grande",-7.103,-78.546,BID,Peru
BID_021,"Tunel Chotano",-6.54,-78.783,BID,Peru
BID_022,"Puente Brena",-12.052,-75.241,BID,Peru
BID_023,"Rio Tulumayo",-11.209,-75.334,BID,Peru
BID_024,"Rumichaca",-11.699,-76.106,BID,Peru
BID_025,"Cumbaza",-6.472,-76.383,BID,Peru
BID_026,"Huayabamba",-7.274,-76.745,BID,Peru
BID_027,"Picota",-6.94,-76.335,BID,Peru
BID_028,"Puente Aguaytia",-9.039,-75.505,BID,Peru
BID_029,"Puente Bella",-9.325,-76.029,BID,Peru
BID_030,"Puente Higueras",-9.922,-76.31,BID,Peru
BID_031,"Puente Perez",-9.348,-75.983,BID,Peru
BID_032,"Puente Tocache",-8.185,-76.507,BID,Peru
BID_033,"Puerto Inca",-9.386,-74.969,BID,Peru
BID_034,"San Rafael",-10.34,-76.182,BID,Peru
BID_035,"Shanao",-6.428,-76.594,BID,Peru
BID_036,"Taruca",-9.851,-76.152,BID,Peru
BID_037,"Tingo Maria",-9.29,-76.002,BID,Peru
BID_038,"Magunchal",-5.89,-78.189,BID,Peru
BID_039,"Chazuta",-6.57,-76.119,BID,Peru
BID_040,"Biavo",-7.255,-76.478,BID,Peru
BID_041,"Pucallpa-Corhidro",-8.362,-74.519,BID,Peru
BID_042,"Puente Chirani",-10.862,-75.006,BID,Peru
BID_043,"Puente Pampas",-13.434,-73.828,BID,Peru
BID_044,"Amaru Mayu",-12.6,-69.125,BID,Peru
BID_045,"Egemsa Km105",-13.183,-72.533,BID,Peru
BID_046,"Puente Stuart",-11.802,-75.49,BID,Peru
BID_047,"Lagarto",-10.607,-73.871,BID,Peru
BID_048,"La Pastora",-12.584,-69.214,BID,Peru
BID_049,"QUIJOS DJ OYACACHI",-0.31832,-77.7898,BID,Ecuador
BID_050,"COSANGA AJ QUIJOS",-0.468555,-77.859405,BID,Ecuador
BID_051,"CEBADAS AJ GUAMOTE",-1.896667,-78.641944,BID,Ecuador
BID_052,"CUTUCHI EN CASPI",-0.74355,-78.60782,BID,Ecuador
BID_053,"PAUTE EN PAUTE(DJ GUALACEO)",-2.75861,-78.74,BID,Ecuador
BID_054,"AGUARICO EN NUEVA LOJA (LA GABARRA)",0.040688,-76.810481,BID,Ecuador
BID_055,"COCA EN SAN SEBASTIAN",-0.342844,-77.007411,BID,Ecuador
BID_056,"NAPO EN FRANCISCO DE ORELLANA",-0.473266,-76.978938,BID,Ecuador
BID_057,"NAPO EN NUEVO ROCAFUERTE",-0.920647,-75.398575,BID,Ecuador
BID_058,"El Sena",-11.47,-67.24,BID,Bolivia
BID_059,"Miraflores",-11.12,-66.62,BID,Bolivia
BID_060,"Pena Amarilla",-11.55,-66.68,BID,Bolivia
BID_061,"Riberalta",-10.99,-66.07,BID,Bolivia
BID_062,"Cachuela Esperanza",-10.56,-65.64,BID,Bolivia
BID_063,"Rurrenabaque",-14.44,-67.53,BID,Bolivia
BID_064,"Puerto Siles",-12.8,-65.0,BID,Bolivia
BID_065,"Camiaco",-15.34,-64.87,BID,Bolivia
BID_066,"Principe Da Beira",-12.43,-64.43,BID,Bolivia
'''


def cargar_estaciones_tabla():
    df = pd.read_csv(BytesIO(ESTACIONES_CSV.encode("utf-8")))
    df["codigo"] = df["codigo"].astype(str).str.strip()
    df["nombre"] = df["nombre"].astype(str).str.strip()
    df["pais"] = df["pais"].astype(str).str.strip().replace(
        {"Peru": "Perú", "PERU": "Perú"}
    )
    df["latitud"] = pd.to_numeric(df["latitud"], errors="coerce")
    df["longitud"] = pd.to_numeric(df["longitud"], errors="coerce")
    df = df.dropna(subset=["latitud", "longitud"])
    df = df[df["pais"].isin(PAISES_LISTA)].drop_duplicates("codigo")

    # Estructura compatible con las funciones originales del dashboard.
    registros = []
    for r in df.itertuples(index=False):
        registros.append({
            "clave": r.codigo,
            "codigo": r.codigo,
            "nombre": r.nombre,
            "lat": float(r.latitud),
            "lon": float(r.longitud),
            "pais": r.pais,
            "tipo": r.tipo,
        })
    return registros


def mapa_general_satelital(paises_gdf, estaciones):
    """Mapa inicial: satélite, límites nacionales y los puntos de la tabla."""
    mapa = folium.Map(
        location=[-9.0, -72.5],
        zoom_start=4,
        tiles=None,
        control_scale=True,
        prefer_canvas=True,
    )
    folium.TileLayer(
        tiles="https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
        attr="Google Satellite",
        name="Google Satélite",
        overlay=False,
        show=True,
        max_zoom=20,
    ).add_to(mapa)
    folium.TileLayer(
        "OpenStreetMap",
        name="OpenStreetMap",
        overlay=False,
        show=False,
    ).add_to(mapa)

    # Contornos nacionales sobre la imagen satelital.
    if paises_gdf is not None and not paises_gdf.empty:
        for _, fila in paises_gdf.iterrows():
            pais = fila["pais"]
            color = COLORES_PAIS.get(pais, "#FFFFFF")
            folium.GeoJson(
                fila.geometry.__geo_interface__,
                name=f"Límite de {pais}",
                style_function=lambda feature, c=color: {
                    "color": c,
                    "weight": 3,
                    "opacity": 1,
                    "fillColor": c,
                    "fillOpacity": 0.025,
                },
                tooltip=f"Límite nacional: {pais}",
            ).add_to(mapa)

    # Sin agrupación (clusters): todos los puntos se ven desde el inicio.
    grupo = folium.FeatureGroup(name="Estaciones hidrológicas", show=True)
    grupo.add_to(mapa)

    for est in estaciones:
        color = COLORES_PAIS.get(est["pais"], "#FFFFFF")
        popup_html = (
            f"<div style='font-family:Arial;min-width:220px'>"
            f"<b>{est['nombre']}</b><hr style='margin:5px 0'>"
            f"<b>Código:</b> {est['codigo']}<br>"
            f"<b>País:</b> {est['pais']}<br>"
            f"<b>Tipo:</b> {est['tipo']}<br>"
            f"<b>Latitud:</b> {est['lat']:.6f}<br>"
            f"<b>Longitud:</b> {est['lon']:.6f}</div>"
        )
        folium.CircleMarker(
            location=[est["lat"], est["lon"]],
            radius=5.5,
            color="#FFFFFF",
            weight=1.4,
            fill=True,
            fill_color=color,
            fill_opacity=0.98,
            tooltip=f"{est['nombre']} | {est['codigo']}",
            popup=folium.Popup(popup_html, max_width=330),
        ).add_to(grupo)

    Fullscreen(position="topleft").add_to(mapa)
    folium.LayerControl(collapsed=True).add_to(mapa)

    if paises_gdf is not None and not paises_gdf.empty:
        xmin, ymin, xmax, ymax = paises_gdf.total_bounds
        mapa.fit_bounds([[ymin - 0.4, xmin - 0.4], [ymax + 0.4, xmax + 0.4]])
    return mapa


def mapa_cuenca_estacion(est, poligono, area_km2, capas_rio_sel, ver_satelite=True):
    """Mapa de detalle: cuenca, río y punto exacto de la estación seleccionada."""
    mapa = folium.Map(
        location=[est["lat"], est["lon"]],
        zoom_start=9,
        tiles=None,
        control_scale=True,
        prefer_canvas=True,
    )
    folium.TileLayer(
        tiles="https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
        attr="Google Satellite",
        name="Google Satélite",
        overlay=False,
        show=ver_satelite,
        max_zoom=20,
    ).add_to(mapa)
    folium.TileLayer(
        "OpenStreetMap",
        name="OpenStreetMap",
        overlay=False,
        show=not ver_satelite,
    ).add_to(mapa)

    if poligono is not None:
        folium.GeoJson(
            {
                "type": "Feature",
                "geometry": poligono.__geo_interface__,
                "properties": {"area_km2": area_km2},
            },
            name="Cuenca / subcuenca",
            style_function=lambda feature: {
                "color": "#FFFFFF",
                "weight": 3,
                "opacity": 1,
                "fillColor": "#F4D03F",
                "fillOpacity": 0.34,
            },
            tooltip=(
                f"Cuenca {est['codigo']}"
                + (f" | Área: {area_km2:,.2f} km²" if area_km2 is not None else "")
            ),
        ).add_to(mapa)

    rios_group = folium.FeatureGroup(name="Río asociado", show=True)
    for nombre_rio, gdf_rio in capas_rio_sel:
        try:
            geojson_rio = gdf_rio[[gdf_rio.geometry.name]].to_json(drop_id=True)
            # Contorno blanco para que el río resalte sobre el satélite.
            folium.GeoJson(
                geojson_rio,
                style_function=lambda feature: {
                    "color": "#FFFFFF",
                    "weight": 6,
                    "opacity": 0.9,
                },
            ).add_to(rios_group)
            folium.GeoJson(
                geojson_rio,
                name=nombre_corto(nombre_rio),
                style_function=lambda feature: {
                    "color": "#00D5FF",
                    "weight": 3.4,
                    "opacity": 1,
                },
                tooltip=f"Río asociado: {nombre_corto(nombre_rio)}",
            ).add_to(rios_group)
        except Exception:
            continue
    rios_group.add_to(mapa)

    # Punto de salida / estación: coordenadas exactas de la tabla proporcionada.
    folium.Marker(
        location=[est["lat"], est["lon"]],
        tooltip=f"{est['codigo']} — {est['nombre']}",
        popup=folium.Popup(
            f"<b>{est['nombre']}</b><br>"
            f"Código: {est['codigo']}<br>"
            f"Latitud: {est['lat']:.6f}<br>"
            f"Longitud: {est['lon']:.6f}",
            max_width=300,
        ),
        icon=folium.Icon(color="red", icon="tint", prefix="fa"),
    ).add_to(mapa)

    if poligono is not None:
        bx1, by1, bx2, by2 = poligono.bounds
        mapa.fit_bounds([[by1, bx1], [by2, bx2]], padding=(35, 35))
    else:
        ext_rio = extension_general(capas_rio_sel) if capas_rio_sel else None
        if ext_rio is not None:
            rx1, ry1, rx2, ry2 = ext_rio
            mapa.fit_bounds([[ry1, rx1], [ry2, rx2]], padding=(35, 35))
        else:
            mapa.location = [est["lat"], est["lon"]]
            mapa.zoom_start = 10

    Fullscreen(position="topleft").add_to(mapa)
    folium.LayerControl(collapsed=True).add_to(mapa)
    return mapa


# ============================================================
# DASHBOARD: VISOR HIDROLÓGICO BID
# ============================================================

st.markdown("""
<style>
    .block-container {padding-top: 1.4rem; padding-bottom: 2rem; max-width: 1500px;}
    [data-testid="stMetric"] {
        background: linear-gradient(135deg, #f7fbff 0%, #eef5fb 100%);
        border: 1px solid #dce8f2; padding: 13px 16px; border-radius: 13px;
    }
    .main-title {font-size: 1.9rem; font-weight: 800; color: #12304a; margin-bottom: 0;}
    .subtle {color: #607487; font-size: .92rem;}
</style>
""", unsafe_allow_html=True)

st.markdown('<p class="main-title">Visor Hidrológico de Cuencas Andino-Amazónicas</p>', unsafe_allow_html=True)
st.markdown('<p class="subtle">Ecuador · Perú · Bolivia | Estaciones, subcuencas y red hidrográfica</p>', unsafe_allow_html=True)

ver_satelite = st.sidebar.checkbox("Usar Google Satélite en mapa de detalle", value=True)
recortar_rio = st.sidebar.checkbox(
    "Recortar el río a la cuenca", value=True,
    help="Desmárcalo para ver el río completo tal como está en el archivo.",
)

# Límites nacionales desde la carpeta sudamerica.
with st.spinner("Leyendo límites nacionales y el inventario de estaciones..."):
    capas_sudamerica, errores_sud = cargar_carpeta("sudamerica")
    clave_sud = firma(capas_sudamerica)
    paises_gdf = construir_paises(clave_sud, capas_sudamerica)
    estaciones = cargar_estaciones_tabla()

estaciones_por_clave = {e["clave"]: e for e in estaciones}
conteo = {pais: sum(e["pais"] == pais for e in estaciones) for pais in PAISES_LISTA}

# Resumen tabular del inventario por país.
st.markdown("### Resumen de estaciones por país")
total_estaciones = len(estaciones)
resumen_paises = pd.DataFrame([
    {
        "País": pais,
        "Estaciones": conteo[pais],
        "Porcentaje": (
            f"{100 * conteo[pais] / total_estaciones:.1f}%"
            if total_estaciones else "0.0%"
        ),
        "Color en el mapa": {
            "Ecuador": "Naranja",
            "Perú": "Azul",
            "Bolivia": "Verde",
        }[pais],
    }
    for pais in PAISES_LISTA
])
fila_total = pd.DataFrame([{
    "País": "TOTAL",
    "Estaciones": total_estaciones,
    "Porcentaje": "100.0%" if total_estaciones else "0.0%",
    "Color en el mapa": "—",
}])
resumen_paises = pd.concat([resumen_paises, fila_total], ignore_index=True)
st.dataframe(
    resumen_paises,
    width="stretch",
    hide_index=True,
    column_config={
        "Estaciones": st.column_config.NumberColumn(format="%d"),
    },
)

st.markdown("### 1. Vista general de estaciones")
st.caption(
    "Mapa interactivo con fondo Google Satélite y límites nacionales. "
    "Todas las estaciones del inventario se ven desde el inicio, "
    "diferenciadas por país: Ecuador (naranja), Perú (azul) y Bolivia (verde). "
    "Haz clic en un punto para consultar nombre, código y coordenadas; "
    "puedes acercar y alejar el mapa."
)

if paises_gdf is None or paises_gdf.empty:
    st.error(
        "No se pudieron identificar los límites de Ecuador, Perú y Bolivia. "
        "Verifica que la carpeta 'sudamerica' contenga los polígonos nacionales "
        "y que exista un campo con el nombre del país, o que los archivos/capas "
        "estén identificados con el nombre del país."
    )
else:
    mapa_general = mapa_general_satelital(paises_gdf, estaciones)
    st.iframe(
        mapa_general.get_root().render(),
        width="stretch",
        height=650,
    )

with st.expander("Consultar inventario completo de estaciones"):
    tabla_estaciones = pd.DataFrame(estaciones)
    tabla_estaciones = tabla_estaciones.rename(columns={
        "codigo": "Código", "nombre": "Nombre de estación",
        "pais": "País", "tipo": "Tipo",
        "lat": "Latitud", "lon": "Longitud",
    })
    st.dataframe(
        tabla_estaciones[["Código", "Nombre de estación", "País", "Tipo", "Latitud", "Longitud"]],
        width="stretch",
        hide_index=True,
    )

st.divider()
st.markdown("### 2. Selección del país y estación de salida")
st.caption(
    "Primero selecciona el país y después la estación. El visor buscará "
    "solamente los archivos de esa estación en 'subcuencas' y "
    "'rios_subcuencas'; no carga todas las geometrías al mismo tiempo."
)
col_pais, col_est = st.columns([1, 2])

with col_pais:
    pais_sel = st.selectbox(
        "Selecciona el país",
        PAISES_LISTA,
        index=None,
        placeholder="Ecuador, Perú o Bolivia",
        key="pais_sel",
    )

estacion_sel = None
with col_est:
    if pais_sel is None:
        st.selectbox(
            "Selecciona la estación / subcuenca",
            [],
            index=None,
            placeholder="Primero selecciona un país",
            disabled=True,
            key="estacion_vacia",
        )
    else:
        lista_estaciones = sorted(
            [e for e in estaciones if e["pais"] == pais_sel],
            key=lambda e: (e["nombre"].casefold(), e["codigo"]),
        )
        claves = [e["clave"] for e in lista_estaciones]
        estacion_sel = st.selectbox(
            f"Selecciona el nombre de la estación o subcuenca ({len(lista_estaciones)} disponibles)",
            claves,
            index=None,
            placeholder="Busca por nombre o código",
            format_func=lambda k: (
                f"{estaciones_por_clave[k]['nombre']}  |  "
                f"{estaciones_por_clave[k]['codigo']}"
            ),
            key=f"estacion_{pais_sel}",
        )

if pais_sel is None:
    st.info("Selecciona Ecuador, Perú o Bolivia para habilitar las estaciones.")
elif estacion_sel is None:
    st.info("Selecciona una estación. El código de la tabla se utiliza para localizar automáticamente su cuenca y su río asociado.")

# Carga bajo demanda: solo se leen las capas correspondientes al código elegido.
if estacion_sel is not None:
    est = estaciones_por_clave[estacion_sel]

    with st.spinner(f"Buscando subcuenca y río asociados al código {est['codigo']}..."):
        capas_subcuenca_sel, errores_sub = cargar_archivos_por_codigo(
            "subcuencas", est["codigo"], es_rio=False
        )
        capas_rio_sel, errores_rio = cargar_archivos_por_codigo(
            "rios_subcuencas", est["codigo"], es_rio=True
        )

    cuenca, metodo_cuenca, distancia = (
        buscar_cuenca_estacion(est, capas_subcuenca_sel)
        if capas_subcuenca_sel
        else (None, "Sin cuenca asociada", None)
    )
    poligono = obtener_poligono(cuenca, capas_subcuenca_sel)

    # Si la capa asociada por código viene partida en varios polígonos,
    # se unen todos para mostrar la cuenca completa (no solo un pedazo).
    n_poligonos = 1
    if cuenca is not None and metodo_cuenca == "Por código de estación":
        gdf_capa_cuenca = next(
            (g for n, g in capas_subcuenca_sel if n == cuenca[0]), None
        )
        if gdf_capa_cuenca is not None and len(gdf_capa_cuenca) > 1:
            try:
                poligono = unir_poligonos(gdf_capa_cuenca)
                n_poligonos = len(gdf_capa_cuenca)
            except Exception:
                pass

    area_cuenca = calcular_area_km2(poligono) if poligono is not None else None

    # Río: primero por código en el nombre del archivo, pero solo se acepta
    # si realmente pasa por la cuenca. Si el archivo con ese código queda en
    # otro lugar, se descarta y se busca por ubicación.
    rios_archivo = list(capas_rio_sel)
    rio_descartado = False
    metodo_rio = "Por código del archivo"

    if capas_rio_sel and poligono is not None:
        capas_recortadas = recortar_rios_a_cuenca(capas_rio_sel, poligono)
        if not capas_recortadas:
            rio_descartado = True
            capas_rio_sel = []
        elif recortar_rio:
            capas_rio_sel = capas_recortadas
            metodo_rio = "Por código del archivo, recortado a la cuenca"
        else:
            metodo_rio = "Por código del archivo, completo (sin recortar)"

    if not capas_rio_sel:
        with st.spinner("Buscando el río dentro de la cuenca..."):
            capas_rio_sel, metodo_rio = rios_por_ubicacion(poligono, est)

    # Si no existe una capa específica de ríos, se informa claramente;
    # no se asigna un río de otra cuenca.
    st.divider()
    st.markdown(f"### 3. Resultado para {est['nombre']}")

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("País", pais_sel)
    k2.metric("Código de estación", est["codigo"])
    k3.metric("Área de cuenca", f"{area_cuenca:,.2f} km²" if area_cuenca is not None else "No disponible")
    k4.metric("Ríos asociados", len(capas_rio_sel))

    mapa_col, ficha_col = st.columns([2.15, 1])
    with mapa_col:
        st.markdown("#### Mapa de cuenca, río y punto de salida")
        mapa_detalle = mapa_cuenca_estacion(
            est, poligono, area_cuenca, capas_rio_sel, ver_satelite=ver_satelite
        )
        st.iframe(
            mapa_detalle.get_root().render(),
            width="stretch",
            height=650,
        )

    with ficha_col:
        st.markdown("#### Ficha de la estación")
        st.write(f"**País:** {est['pais']}")
        st.write(f"**Nombre:** {est['nombre']}")
        st.write(f"**Código:** `{est['codigo']}`")
        st.write(f"**Tipo:** {est['tipo']}")
        st.write(f"**Latitud:** {est['lat']:.6f}")
        st.write(f"**Longitud:** {est['lon']:.6f}")

        if cuenca is not None and poligono is not None:
            st.success(f"Subcuenca encontrada: {nombre_corto(cuenca[0])}")
            st.caption(f"Método de asociación: {metodo_cuenca}")
            if n_poligonos > 1:
                st.caption(f"Se unieron {n_poligonos} polígonos de la capa para mostrar la cuenca completa.")
            if area_cuenca is not None:
                st.metric("Superficie delimitada", f"{area_cuenca:,.2f} km²")
        else:
            st.warning(
                f"No se encontró una capa de subcuenca para el código {est['codigo']} "
                "en la carpeta 'subcuencas'. Revisa que el nombre del archivo o "
                "de la capa GPKG incluya ese código."
            )

        if capas_rio_sel:
            st.write("**Río(s) asociado(s):**")
            for nombre_rio, _ in capas_rio_sel:
                st.write(f"• {nombre_corto(nombre_rio)}")
            st.caption(f"Método de asociación del río: {metodo_rio}")
            if rio_descartado:
                st.caption(
                    "El archivo de río con este código no pasa por la cuenca "
                    "seleccionada, por eso se usó la búsqueda por ubicación."
                )
        else:
            st.warning(
                f"No se encontró un río asociado al código {est['codigo']} "
                "ni dentro de la cuenca (carpetas 'rios_subcuencas' y 'rios')."
            )

    with st.expander("Ver atributos de la capa de subcuenca"):
        if cuenca is not None:
            nombre_capa, indice = cuenca
            gdf_capa = next((g for n, g in capas_subcuenca_sel if n == nombre_capa), None)
            if gdf_capa is not None:
                if indice is not None and indice in gdf_capa.index:
                    attrs = gdf_capa.loc[[indice]].drop(
                        columns=[gdf_capa.geometry.name], errors="ignore"
                    )
                else:
                    attrs = gdf_capa.drop(
                        columns=[gdf_capa.geometry.name], errors="ignore"
                    )
                if attrs.empty:
                    st.info("La capa no contiene atributos adicionales.")
                else:
                    st.dataframe(attrs, width="stretch", hide_index=True)
        else:
            st.info("No hay atributos porque no se encontró la geometría.")

    with st.expander("Diagnóstico de cuenca y río"):
        filas = []
        if poligono is not None:
            bx = poligono.bounds
            filas.append({
                "Elemento": "Cuenca",
                "Archivo": nombre_corto(cuenca[0]) if cuenca else "-",
                "Polígonos / tramos": n_poligonos,
                "Tramos dentro de la cuenca": "-",
                "Extensión (lon/lat mín → máx)":
                    f"{bx[0]:.3f}, {bx[1]:.3f} → {bx[2]:.3f}, {bx[3]:.3f}",
            })
        area_diag = None
        if poligono is not None:
            try:
                area_diag = poligono.buffer(0.02)
            except Exception:
                area_diag = None
        for nombre_r, gdf_r in rios_archivo:
            tb = gdf_r.total_bounds
            dentro = "-"
            if area_diag is not None:
                try:
                    dentro = int(len(gdf_r.sindex.query(area_diag, predicate="intersects")))
                except Exception:
                    pass
            filas.append({
                "Elemento": "Río (archivo por código)",
                "Archivo": nombre_corto(nombre_r),
                "Polígonos / tramos": len(gdf_r),
                "Tramos dentro de la cuenca": dentro,
                "Extensión (lon/lat mín → máx)":
                    f"{tb[0]:.3f}, {tb[1]:.3f} → {tb[2]:.3f}, {tb[3]:.3f}",
            })
        if rios_archivo == [] :
            filas.append({
                "Elemento": "Río (archivo por código)",
                "Archivo": "no encontrado",
                "Polígonos / tramos": 0,
                "Tramos dentro de la cuenca": "-",
                "Extensión (lon/lat mín → máx)": "-",
            })
        for nombre_r, gdf_r in capas_rio_sel:
            tb = gdf_r.total_bounds
            filas.append({
                "Elemento": "Río mostrado en el mapa",
                "Archivo": nombre_corto(nombre_r),
                "Polígonos / tramos": len(gdf_r),
                "Tramos dentro de la cuenca": "-",
                "Extensión (lon/lat mín → máx)":
                    f"{tb[0]:.3f}, {tb[1]:.3f} → {tb[2]:.3f}, {tb[3]:.3f}",
            })
        st.dataframe(pd.DataFrame(filas).astype(str), width="stretch", hide_index=True)
        st.caption(
            "Si el río mostrado no cubre toda la cuenca, compara las extensiones: "
            "indican si el archivo del río realmente llega hasta donde llega la cuenca."
        )

    errores = errores_sub + errores_rio
    if errores:
        with st.expander(f"Advertencias de lectura ({len(errores)})"):
            st.code("\n".join(errores[:40]))

st.divider()
st.caption(
    f"Visor Hidrológico BID | Inventario de {len(estaciones)} estaciones | "
    "Áreas calculadas en proyección equivalente EPSG:6933"
)