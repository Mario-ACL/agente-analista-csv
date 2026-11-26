"""
Genera datos/ventas.csv: ~5.000 ventas del primer semestre de 2026,
con "suciedad" plantada a propósito para que el agente tenga que explorar
antes de calcular:

  1. fecha:            dos formatos mezclados ("2026-03-05" y "05/03/2026", día primero)
  2. region:           mayúsculas/espacios inconsistentes ("Norte", "norte ", "NORTE")
  3. precio_unitario:  ~10% de filas como texto con formato pesos ("$1.250.000")
  4. descuento:        ~8% de nulos (significa "sin descuento")

Al final imprime las respuestas correctas (calculadas sobre los datos limpios)
para poder verificar si el agente acierta.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

SEMILLA = 42
N_FILAS = 5000
SALIDA = Path(__file__).parent / "datos" / "ventas.csv"

PRODUCTOS = {
    # producto: (categoria, precio en COP)
    "Audífonos": ("Electrónica", 180_000),
    "Teclado": ("Electrónica", 250_000),
    "Monitor": ("Electrónica", 950_000),
    "Portátil": ("Electrónica", 3_200_000),
    "Licuadora": ("Hogar", 320_000),
    "Cafetera": ("Hogar", 450_000),
    "Aspiradora": ("Hogar", 780_000),
    "Lámpara": ("Oficina", 120_000),
    "Silla ergonómica": ("Oficina", 890_000),
    "Escritorio": ("Oficina", 1_150_000),
}

VENDEDORES = {
    "Norte": ["Ana Gómez", "Luis Pérez"],
    "Sur": ["Marta Ríos", "Jorge Díaz"],
    "Centro": ["Carlos Ruiz", "Sofía León", "Pedro Mora"],
    "Oriente": ["Laura Vega", "Andrés Gil"],
    "Occidente": ["Diana Cano", "Felipe Rojas", "Paula Niño"],
}

# Crecimiento de Q1 a Q2 por región (Oriente es la historia del dataset)
CRECIMIENTO_Q2 = {"Norte": 1.05, "Sur": 0.92, "Centro": 1.10, "Oriente": 1.55, "Occidente": 1.00}


def generar_limpio(rng: np.random.Generator) -> pd.DataFrame:
    dias = pd.date_range("2026-01-01", "2026-06-30", freq="D")
    es_q2 = dias.month >= 4
    regiones = list(VENDEDORES)
    nombres = list(PRODUCTOS)

    filas = []
    for i in range(N_FILAS):
        region = rng.choice(regiones)
        # Fecha: en Q2 cada región se escala por su crecimiento
        pesos = np.where(es_q2, CRECIMIENTO_Q2[region], 1.0)
        fecha = rng.choice(dias, p=pesos / pesos.sum())
        # En Oriente, durante Q2, el Monitor se vende mucho más
        pesos_prod = np.ones(len(nombres))
        if region == "Oriente" and pd.Timestamp(fecha).month >= 4:
            pesos_prod[nombres.index("Monitor")] = 4.0
        producto = rng.choice(nombres, p=pesos_prod / pesos_prod.sum())
        categoria, precio = PRODUCTOS[producto]
        filas.append(
            {
                "id_venta": 10_000 + i,
                "fecha": pd.Timestamp(fecha),
                "region": region,
                "vendedor": rng.choice(VENDEDORES[region]),
                "producto": producto,
                "categoria": categoria,
                "cantidad": int(rng.integers(1, 6)),
                "precio_unitario": precio,
                "descuento": float(rng.choice([0, 0.05, 0.10, 0.15, 0.20])),
            }
        )
    df = pd.DataFrame(filas).sort_values("fecha").reset_index(drop=True)
    df["id_venta"] = range(10_000, 10_000 + len(df))
    return df


def ensuciar(df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    sucio = df.copy()
    n = len(sucio)

    # 1. Fechas: 30% en formato DD/MM/YYYY
    formato_dmy = rng.random(n) < 0.30
    sucio["fecha"] = np.where(
        formato_dmy, df["fecha"].dt.strftime("%d/%m/%Y"), df["fecha"].dt.strftime("%Y-%m-%d")
    )

    # 2. Regiones con mayúsculas y espacios inconsistentes (~15%)
    def variar(r: str) -> str:
        return rng.choice([r.lower(), r.upper(), r + " ", " " + r.lower()])

    mascara = rng.random(n) < 0.15
    sucio.loc[mascara, "region"] = [variar(r) for r in sucio.loc[mascara, "region"]]

    # 3. Precios como texto "$1.250.000" (~10%)
    sucio["precio_unitario"] = sucio["precio_unitario"].astype(object)
    mascara = rng.random(n) < 0.10
    sucio.loc[mascara, "precio_unitario"] = [
        "$" + f"{p:,}".replace(",", ".") for p in df.loc[mascara, "precio_unitario"]
    ]

    # 4. Descuento nulo (~8%): en los datos limpios equivale a 0
    mascara = rng.random(n) < 0.08
    sucio.loc[mascara, "descuento"] = np.nan
    df.loc[mascara, "descuento"] = 0.0  # mantener la verdad consistente

    return sucio


def respuestas_correctas(df: pd.DataFrame) -> dict:
    df = df.assign(
        ingreso=df["cantidad"] * df["precio_unitario"] * (1 - df["descuento"]),
        trimestre=np.where(df["fecha"].dt.month <= 3, "Q1", "Q2"),
    )
    por_region = df.pivot_table(index="region", columns="trimestre", values="ingreso", aggfunc="sum")
    por_region["crecimiento_%"] = (por_region["Q2"] / por_region["Q1"] - 1) * 100
    mejor_region = por_region["crecimiento_%"].idxmax()

    q2_mejor = df[(df["region"] == mejor_region) & (df["trimestre"] == "Q2")]
    top_producto = q2_mejor.groupby("producto")["ingreso"].sum().sort_values(ascending=False)

    top_vendedores = df.groupby("vendedor")["ingreso"].sum().sort_values(ascending=False).head(3)

    elec = df[df["categoria"] == "Electrónica"]
    unidades_mes = elec.groupby(elec["fecha"].dt.month)["cantidad"].sum()

    return {
        "crecimiento_por_region_%": por_region["crecimiento_%"].round(1).to_dict(),
        "region_mayor_crecimiento": mejor_region,
        "producto_top_q2_en_esa_region": top_producto.index[0],
        "ingreso_producto_top": round(float(top_producto.iloc[0])),
        "top3_vendedores_por_ingreso": {k: round(float(v)) for k, v in top_vendedores.items()},
        "mes_con_mas_unidades_electronica": int(unidades_mes.idxmax()),
        "unidades_ese_mes": int(unidades_mes.max()),
        "ingreso_total_semestre": round(float(df["ingreso"].sum())),
    }


def main() -> None:
    rng = np.random.default_rng(SEMILLA)
    limpio = generar_limpio(rng)
    sucio = ensuciar(limpio, rng)

    SALIDA.parent.mkdir(exist_ok=True)
    sucio.to_csv(SALIDA, index=False, encoding="utf-8")
    print(f"✔ {len(sucio)} filas escritas en {SALIDA}")

    verdad = respuestas_correctas(limpio)
    (SALIDA.parent / "respuestas_correctas.json").write_text(
        json.dumps(verdad, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\nRespuestas correctas (para verificar al agente):")
    print(json.dumps(verdad, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
