# -*- coding: utf-8 -*-
from pathlib import Path
from io import StringIO
import re
import unicodedata
import warnings

import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
import geopandas as gpd
import pyogrio
import folium
from folium.plugins import MarkerCluster, Fullscreen

warnings.filterwarnings("ignore")

# ============================================================
# CONFIGURACIÓN
# ============================================================

st.set_page_config(
    page_title="Visor Hidrológico BID",
    page_icon="🌎",
    layout="wide",
    initial_sidebar_state="collapsed",
)

ROOT = Path(__file__).resolve().parent
CARPETAS = {
    "sudamerica": ROOT / "sudamerica",
    "subcuencas": ROOT / "subcuencas",
    "rios_subcuencas": ROOT / "rios_subcuencas",
    "rios": ROOT / "rios",
}
PAISES = ["Ecuador", "Perú", "Bolivia"]
ALIAS_PAIS = {"ECUADOR": "Ecuador", "PERU": "Perú", "BOLIVIA": "Bolivia"}
COLORES = {"Ecuador": "#E67E22", "Perú": "#2471A3", "Bolivia": "#148F77"}
COLOR_CUENCA = "#F4D03F"
COLOR_RIO = "#00BFFF"
CRS_AREA = "EPSG:6933"

# Inventario integrado: 148 estaciones, con código, nombre y coordenadas
# exactamente según la tabla entregada.
ESTACIONES_CSV = r'''codigo,nombre,latitud,longitud,tipo,pais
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
BID_066,"Principe Da Beira",-12.43,-64.43,BID,Bolivia'''


@st.cache_data(show_spinner=False)
def cargar_estaciones():
    df = pd.read_csv(StringIO(ESTACIONES_CSV))
    df["codigo"] = df["codigo"].astype(str).str.strip()
    df["nombre"] = df["nombre"].astype(str).str.strip()
    df["pais"] = df["pais"].astype(str).str.strip().replace({"Peru": "Perú", "PERU": "Perú"})
    df["latitud"] = pd.to_numeric(df["latitud"], errors="coerce")
    df["longitud"] = pd.to_numeric(df["longitud"], errors="coerce")
    df = df.dropna(subset=["latitud", "longitud"])
    df = df[df["pais"].isin(PAISES)].drop_duplicates("codigo")
    return df.reset_index(drop=True)


# ============================================================
# UTILIDADES VECTORIALES
# ============================================================

def normalizar(valor):
    t = unicodedata.normalize("NFKD", str(valor))
    return "".join(c for c in t if not unicodedata.combining(c)).upper().strip()


def pais_desde_texto(valor):
    n = normalizar(valor)
    for clave, pais in ALIAS_PAIS.items():
        if clave in n:
            return pais
    return None


def clave_codigo(valor):
    return re.sub(r"[^A-Z0-9]", "", normalizar(valor))


def nombre_corto(nombre):
    return str(nombre).split("/")[-1].split(" - ")[0]


def base_nombre_rio(nombre):
    return re.sub(r"[\s_\-.]*RIOS?$", "", nombre_corto(nombre), flags=re.I)


def buscar_archivos(carpeta):
    if not carpeta.exists():
        return []
    return sorted(
        [p for p in carpeta.rglob("*")
         if p.is_file() and p.suffix.lower() in (".shp", ".gpkg")],
        key=lambda p: str(p).lower()
    )


def capas_de_archivo(archivo):
    if archivo.suffix.lower() != ".gpkg":
        return [None]
    return [
        str(row[0]) for row in pyogrio.list_layers(str(archivo))
        if row[0] is not None and str(row[1]).lower() != "none"
    ]


def etiqueta_capa(carpeta, archivo, capa):
    base = archivo.relative_to(carpeta).with_suffix("").as_posix()
    return f"{base} - {capa}" if capa is not None else base


@st.cache_resource(show_spinner=False, max_entries=40)
def leer_capa(ruta, capa, mtime):
    if capa is None:
        gdf = gpd.read_file(ruta, engine="pyogrio")
    else:
        gdf = gpd.read_file(ruta, layer=capa, engine="pyogrio")
    if gdf.empty:
        return None
    if gdf.crs is None:
        raise ValueError(f"CRS no definido: {ruta}")
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()
    if gdf.empty:
        return None
    if gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs("EPSG:4326")
    return gdf.reset_index(drop=True)


def cargar_carpetas(nombre):
    carpeta = CARPETAS[nombre]
    salida, errores = [], []
    for archivo in buscar_archivos(carpeta):
        try:
            for capa in capas_de_archivo(archivo):
                try:
                    gdf = leer_capa(str(archivo), capa, archivo.stat().st_mtime)
                    if gdf is not None:
                        salida.append((etiqueta_capa(carpeta, archivo, capa), gdf))
                except Exception as exc:
                    errores.append(f"{archivo.name}/{capa}: {exc}")
        except Exception as exc:
            errores.append(f"{archivo.name}: {exc}")
    return salida, errores


# ============================================================
# LÍMITES DE ECUADOR, PERÚ Y BOLIVIA
# ============================================================

def columna_pais(gdf):
    for col in gdf.columns:
        if col == gdf.geometry.name or pd.api.types.is_numeric_dtype(gdf[col]):
            continue
        vals = gdf[col].dropna().astype(str).unique()[:3000]
        if any(pais_desde_texto(v) for v in vals):
            return col
    return None


@st.cache_resource(show_spinner=False, max_entries=3)
def construir_limites(firma_archivos):
    partes = []
    carpeta = CARPETAS["sudamerica"]
    for archivo in buscar_archivos(carpeta):
        for capa in capas_de_archivo(archivo):
            try:
                gdf = leer_capa(str(archivo), capa, archivo.stat().st_mtime)
                if gdf is None:
                    continue
                col = columna_pais(gdf)
                if col:
                    paises = gdf[col].map(pais_desde_texto)
                else:
                    pais = pais_desde_texto(archivo.stem)
                    if pais is None and capa:
                        pais = pais_desde_texto(capa)
                    if pais is None:
                        continue
                    paises = pd.Series([pais] * len(gdf), index=gdf.index)
                tmp = gpd.GeoDataFrame(
                    {"pais": paises, "geometry": gdf.geometry},
                    geometry="geometry", crs="EPSG:4326"
                )
                tmp = tmp[tmp.pais.isin(PAISES)]
                if not tmp.empty:
                    partes.append(tmp)
            except Exception:
                continue

    if not partes:
        return gpd.GeoDataFrame(
            {"pais": [], "geometry": []}, geometry="geometry", crs="EPSG:4326"
        )

    todo = gpd.GeoDataFrame(
        pd.concat(partes, ignore_index=True),
        geometry="geometry", crs="EPSG:4326"
    )
    todo["geometry"] = todo.geometry.buffer(0)
    todo = todo.dissolve(by="pais", as_index=False)

    # Excluir islas y conservar el componente continental principal.
    principales = []
    for geom in todo.geometry:
        if geom.geom_type == "Polygon":
            principales.append(geom)
        else:
            polys = [g for g in getattr(geom, "geoms", [])
                     if g.geom_type == "Polygon" and not g.is_empty]
            principales.append(max(polys, key=lambda x: x.area) if polys else geom)
    todo = todo.copy()
    todo.geometry = principales
    return todo


def geom_del_pais(limites, pais):
    if limites.empty:
        return None
    filas = limites[limites.pais == pais]
    return None if filas.empty else filas.geometry.union_all()


# ============================================================
# MAPA GENERAL DE TODAS LAS ESTACIONES
# ============================================================

def mapa_general(estaciones, limites):
    m = folium.Map(location=[-8.5, -73.5], zoom_start=4,
                   tiles="CartoDB positron", control_scale=True)

    if not limites.empty:
        for _, row in limites.iterrows():
            color = COLORES[row.pais]
            folium.GeoJson(
                row.geometry.__geo_interface__,
                name=f"Límite {row.pais}",
                style_function=lambda f, c=color: {
                    "color": c, "weight": 2.5, "fillColor": c, "fillOpacity": 0.035
                },
                tooltip=row.pais,
            ).add_to(m)

    cluster = MarkerCluster(name="Estaciones").add_to(m)
    for e in estaciones.itertuples(index=False):
        color = COLORES[e.pais]
        html = (
            f"<b>{e.codigo}</b><br>{e.nombre}<hr>"
            f"País: {e.pais}<br>Tipo: {e.tipo}<br>"
            f"Latitud: {e.latitud:.6f}<br>Longitud: {e.longitud:.6f}"
        )
        folium.CircleMarker(
            [e.latitud, e.longitud], radius=6, color="white", weight=1.4,
            fill=True, fill_color=color, fill_opacity=0.98,
            tooltip=f"{e.codigo} — {e.nombre}",
            popup=folium.Popup(html, max_width=320),
        ).add_to(cluster)

    Fullscreen(position="topleft").add_to(m)
    folium.LayerControl(collapsed=True).add_to(m)

    if not limites.empty:
        b = limites.total_bounds
        m.fit_bounds([[b[1] - 0.5, b[0] - 0.5], [b[3] + 0.5, b[2] + 0.5]])
    return m


# ============================================================
# CUENCAS/SUBCUENCAS DISPONIBLES POR PAÍS
# ============================================================

def asignar_pais_capa(gdf, limites):
    if gdf is None or gdf.empty or limites.empty:
        return None
    geom = gdf.geometry.union_all()
    geom_m = gpd.GeoSeries([geom], crs="EPSG:4326").to_crs(CRS_AREA).iloc[0]
    mejor, area_max = None, 0
    for _, row in limites.iterrows():
        try:
            pais_m = gpd.GeoSeries([row.geometry], crs="EPSG:4326").to_crs(CRS_AREA).iloc[0]
            if geom_m.intersects(pais_m):
                area = geom_m.intersection(pais_m).area
                if area > area_max:
                    mejor, area_max = row.pais, area
        except Exception:
            pass
    return mejor


def area_km2(geom):
    return float(gpd.GeoSeries([geom], crs="EPSG:4326").to_crs(CRS_AREA).area.iloc[0]) / 1e6


def opciones_cuencas(pais, limites):
    capas, errores = cargar_carpetas("subcuencas")
    opciones = []
    for nombre, gdf in capas:
        if asignar_pais_capa(gdf, limites) != pais:
            continue
        geom = gdf.geometry.union_all()
        opciones.append({
            "id": nombre,
            "codigo": nombre_corto(nombre),
            "nombre": nombre,
            "poligonos": len(gdf),
            "area": area_km2(geom),
        })
    opciones.sort(key=lambda x: (x["codigo"], x["nombre"]))
    return opciones, errores


# ============================================================
# RÍOS ASOCIADOS
# ============================================================

def coincide_codigo(codigo, nombre):
    a, b = clave_codigo(codigo), clave_codigo(nombre_corto(nombre))
    if not a or not b:
        return False
    if a == b or a in b:
        return True
    ma, mb = re.match(r"^([A-Z]+)(\d+)$", a), re.match(r"^([A-Z]+)(\d+)$", b)
    return bool(ma and mb and ma.group(1) == mb.group(1)
                and int(ma.group(2)) == int(mb.group(2)))


def buscar_rios(codigo, poligono):
    capas, errores = cargar_carpetas("rios_subcuencas")
    encontrados = [
        (n, g) for n, g in capas
        if coincide_codigo(codigo, base_nombre_rio(n))
    ]
    if encontrados:
        return encontrados, errores, "Capas asociadas por código"

    # Respaldo: recorte de la red hidrográfica general al polígono seleccionado.
    generales, err = cargar_carpetas("rios")
    errores += err
    recortados = []
    for nombre, gdf in generales:
        try:
            sel = gdf[gdf.geometry.intersects(poligono)].copy()
            if sel.empty:
                continue
            sel.geometry = sel.geometry.intersection(poligono)
            sel = sel[sel.geometry.notna() & ~sel.geometry.is_empty]
            if not sel.empty:
                recortados.append((nombre, sel))
        except Exception:
            continue
    return recortados, errores, "Red general recortada a la cuenca"


# ============================================================
# MAPA DETALLADO DE CUENCA
# ============================================================

def mapa_detalle(pais, opcion, gdf_cuenca, rios, estaciones_pais):
    m = folium.Map(location=[-8.5, -73.5], zoom_start=8, tiles=None,
                   control_scale=True)
    folium.TileLayer(
        tiles="https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
        attr="Google Satellite", name="Google Satélite", overlay=False, show=True,
        max_zoom=20,
    ).add_to(m)
    folium.TileLayer("OpenStreetMap", name="OpenStreetMap",
                     overlay=False, show=False).add_to(m)

    for geom in gdf_cuenca.geometry:
        folium.GeoJson(
            geom.__geo_interface__,
            name="Cuenca/subcuenca",
            style_function=lambda f: {
                "color": "#FFFFFF", "weight": 2.8,
                "fillColor": COLOR_CUENCA, "fillOpacity": 0.34,
            },
            tooltip=f"{opcion['codigo']} | {opcion['area']:,.2f} km²",
        ).add_to(m)

    grupo_rios = folium.FeatureGroup(name="Ríos", show=True)
    for nombre, gdf in rios:
        folium.GeoJson(
            gdf.to_json(drop_id=True),
            style_function=lambda f: {"color": COLOR_RIO, "weight": 2.7},
            tooltip=nombre,
        ).add_to(grupo_rios)
    grupo_rios.add_to(m)

    # Mostrar estaciones del país dentro de la cuenca o coincidentes por código.
    geom_total = gdf_cuenca.geometry.union_all()
    grupo_est = folium.FeatureGroup(name="Estaciones", show=True)
    from shapely.geometry import Point
    for e in estaciones_pais.itertuples(index=False):
        p = Point(e.longitud, e.latitud)
        try:
            relacionado = geom_total.intersects(p) or coincide_codigo(opcion["codigo"], e.codigo)
        except Exception:
            relacionado = coincide_codigo(opcion["codigo"], e.codigo)
        if relacionado:
            folium.CircleMarker(
                [e.latitud, e.longitud], radius=7, color="white", weight=1.5,
                fill=True, fill_color=COLORES[e.pais], fill_opacity=1,
                tooltip=f"{e.codigo} — {e.nombre}",
                popup=f"<b>{e.codigo}</b><br>{e.nombre}",
            ).add_to(grupo_est)
    grupo_est.add_to(m)

    b = gdf_cuenca.total_bounds
    m.fit_bounds([[b[1], b[0]], [b[3], b[2]]], padding=(25, 25))
    Fullscreen(position="topleft").add_to(m)
    folium.LayerControl(collapsed=True).add_to(m)
    return m


# ============================================================
# INTERFAZ STREAMLIT
# ============================================================

st.title("Visor Hidrológico de Cuencas Andino-Amazónicas")
st.caption("Ecuador · Perú · Bolivia | Estaciones, cuencas, subcuencas y ríos")

estaciones = cargar_estaciones()
conteo = estaciones.groupby("pais").size().to_dict()

# PORTADA: indicadores por país y mapa completo.
a, b, c, d = st.columns(4)
a.metric("Total de estaciones", len(estaciones))
b.metric("Perú", conteo.get("Perú", 0))
c.metric("Ecuador", conteo.get("Ecuador", 0))
d.metric("Bolivia", conteo.get("Bolivia", 0))

st.markdown("---")
st.subheader("1. Mapa general de estaciones")

archivos_limites = buscar_archivos(CARPETAS["sudamerica"])
firma = "|".join(f"{p}:{p.stat().st_mtime}" for p in archivos_limites)

with st.spinner("Cargando límites nacionales..."):
    limites = construir_limites(firma)

if limites.empty:
    st.error(
        "No se identificaron los límites nacionales. Revisa la carpeta "
        "'sudamerica': debe contener los polígonos de Ecuador, Perú y Bolivia "
        "y un atributo con el nombre del país (o archivos nombrados por país)."
    )
else:
    m_general = mapa_general(estaciones, limites)
    components.html(m_general.get_root().render(), height=630, scrolling=False)

st.caption(
    "Los marcadores usan las coordenadas de la tabla entregada. "
    "Haz clic en cada punto para consultar código, nombre, país y coordenadas."
)

with st.expander("Ver tabla completa de estaciones"):
    st.dataframe(
        estaciones.rename(columns={
            "codigo": "Código", "nombre": "Estación",
            "latitud": "Latitud", "longitud": "Longitud",
            "tipo": "Tipo", "pais": "País",
        }),
        use_container_width=True, hide_index=True
    )

st.markdown("---")
st.subheader("2. Seleccionar país")

pais_sel = st.selectbox(
    "País de análisis",
    PAISES,
    index=None,
    placeholder="Selecciona Ecuador, Perú o Bolivia",
    key="pais_sel",
)

if pais_sel is None:
    st.info("Selecciona un país para listar sus cuencas y subcuencas.")
    st.stop()

estaciones_pais = estaciones[estaciones.pais == pais_sel].copy()
geom_pais = geom_del_pais(limites, pais_sel)

x, y = st.columns(2)
x.metric(f"Estaciones de {pais_sel}", len(estaciones_pais))
y.metric("Tipos de estación", estaciones_pais.tipo.nunique())

st.markdown("---")
st.subheader(f"3. Seleccionar cuenca o subcuenca de {pais_sel}")

with st.spinner(f"Identificando capas ubicadas en {pais_sel}..."):
    opciones, errores_sub = opciones_cuencas(pais_sel, limites)

if not opciones:
    st.warning(
        f"No se encontraron cuencas/subcuencas dentro de {pais_sel}. "
        "Verifica los archivos de la carpeta 'subcuencas' y sus CRS."
    )
    if errores_sub:
        with st.expander("Errores de lectura"):
            st.code("\n".join(errores_sub[:30]))
    st.stop()

st.success(f"Se encontraron {len(opciones)} capas de cuencas/subcuencas.")
por_id = {o["id"]: o for o in opciones}

cuenca_id = st.selectbox(
    "Cuenca / subcuenca",
    [o["id"] for o in opciones],
    index=None,
    placeholder="Selecciona la cuenca que deseas visualizar",
    format_func=lambda k: (
        f"{por_id[k]['codigo']} | {por_id[k]['poligonos']} polígono(s)"
    ),
    key=f"cuenca_{pais_sel}",
)

if cuenca_id is None:
    st.info("Selecciona una cuenca para cargar su ficha técnica y mapa.")
    st.stop()

opcion = por_id[cuenca_id]

with st.spinner(f"Cargando {opcion['codigo']}..."):
    capas_sub, errores_carga = cargar_carpetas("subcuencas")
gdf_cuenca = next((g for n, g in capas_sub if n == cuenca_id), None)

if gdf_cuenca is None or gdf_cuenca.empty:
    st.error("No se pudo cargar la geometría de la cuenca seleccionada.")
    st.stop()

poligono = gdf_cuenca.geometry.union_all()
area = area_km2(poligono)
gdf_m = gdf_cuenca.to_crs(CRS_AREA)
perimetro = float(gdf_m.geometry.length.sum()) / 1000

with st.spinner("Buscando ríos asociados..."):
    rios, errores_rios, metodo_rio = buscar_rios(opcion["codigo"], poligono)

# Estaciones contenidas en el polígono o relacionadas por código.
from shapely.geometry import Point
estaciones_rel = []
for e in estaciones_pais.itertuples(index=False):
    try:
        if poligono.intersects(Point(e.longitud, e.latitud)) or coincide_codigo(opcion["codigo"], e.codigo):
            estaciones_rel.append(e)
    except Exception:
        if coincide_codigo(opcion["codigo"], e.codigo):
            estaciones_rel.append(e)

st.markdown("---")
st.subheader("4. Ficha técnica de la cuenca")

k1, k2, k3, k4 = st.columns(4)
k1.metric("Área", f"{area:,.2f} km²")
k2.metric("Perímetro", f"{perimetro:,.2f} km")
k3.metric("Polígonos", len(gdf_cuenca))
k4.metric("Estaciones relacionadas", len(estaciones_rel))

st.write(f"**País:** {pais_sel}")
st.write(f"**Código/capa:** {opcion['codigo']}")
st.write(f"**Nombre de la capa:** {opcion['nombre']}")
st.write(f"**Asociación de ríos:** {metodo_rio} ({len(rios)} capa(s))")

col_mapa, col_info = st.columns([2.1, 1])
with col_mapa:
    st.markdown("#### Mapa de cuenca, ríos y estaciones")
    m_detalle = mapa_detalle(pais_sel, {**opcion, "area": area},
                             gdf_cuenca, rios, estaciones_pais)
    components.html(m_detalle.get_root().render(), height=650, scrolling=False)

with col_info:
    st.markdown("#### Resumen")
    st.write(f"**País:** {pais_sel}")
    st.write(f"**Código:** {opcion['codigo']}")
    st.write(f"**Área:** {area:,.2f} km²")
    st.write(f"**Perímetro:** {perimetro:,.2f} km")
    st.write(f"**Polígonos:** {len(gdf_cuenca)}")
    st.write(f"**Capas de ríos:** {len(rios)}")
    st.write(f"**Estaciones:** {len(estaciones_rel)}")

    if estaciones_rel:
        tabla = pd.DataFrame([{
            "Código": e.codigo, "Estación": e.nombre,
            "Latitud": e.latitud, "Longitud": e.longitud
        } for e in estaciones_rel])
        st.dataframe(tabla, use_container_width=True, hide_index=True)
    else:
        st.info("No se encontraron estaciones dentro de esta cuenca ni por coincidencia de código.")

with st.expander("Atributos originales de la capa"):
    atributos = gdf_cuenca.drop(columns=[gdf_cuenca.geometry.name], errors="ignore")
    if atributos.empty:
        st.info("La capa no contiene campos adicionales; solo geometría.")
    else:
        st.dataframe(atributos, use_container_width=True, hide_index=True)

errores = errores_sub + errores_carga + errores_rios
if errores:
    with st.expander(f"Advertencias de lectura ({len(errores)})"):
        st.code("\n".join(errores[:50]))

st.markdown("---")
st.caption("Visor Hidrológico BID | Inventario de 148 estaciones | Áreas en EPSG:6933")
