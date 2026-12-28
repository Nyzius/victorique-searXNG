"""Consulta o estado da lista local com a biblioteca oficial da Proton no sistema."""

import json
import re
import sys
from pathlib import Path
import requests
from proton.vpn.platform.core import ServerStatus

HOME = Path.home()
DB = HOME / ".cache/Proton/VPN/serverlist.json"
GLUETUN = Path(__file__).resolve().parents[1] / "rede/gluetun/servers/protonvpn.json"


def measure():
    catalog = json.loads(DB.read_bytes())
    token = catalog["StatusID"]
    if not re.fullmatch(r"[A-Za-z0-9_=.+-]{1,512}", token):
        raise ValueError("StatusID inválido")
    allowed = {
        (s["server_name"], s["hostname"], ip)
        for s in json.loads(GLUETUN.read_bytes())["servers"]
        if s.get("free") and s.get("vpn") == "wireguard"
        for ip in s["ips"]
    }
    with requests.Session() as session:
        session.trust_env = False
        session.proxies = {"https": "http://127.0.0.1:8118"}
        with session.get(
            "https://vpn-api.proton.me/vpn/v2/status/" + token + "/binary",
            headers={"User-Agent": "Victorique/1.0 (Linux)"},
            timeout=(5, 9),
            stream=True,
            allow_redirects=False,
        ) as r:
            if r.status_code != 200 or "application/octet-stream" not in r.headers.get("Content-Type", ""):
                raise ValueError("status indisponível")
            binary = r.raw.read(2_000_001, decode_content=True)
            if len(binary) > 2_000_000:
                raise ValueError("Resposta grande demais")
    # O SDK exige uma localização para o Score. Descartamos o Score e só usamos a carga.
    info = ServerStatus(catalog, user_location={"Latitude": 0.0, "Longitude": 0.0}, user_country="BR")
    loads = info.compute_loads(binary)
    result = []
    for row, stat in zip(catalog["LogicalServers"], loads, strict=True):
        if row["Tier"] != 0 or not stat["IsEnabled"] or not stat["IsVisible"]:
            continue
        if not any((row["Name"], s["Domain"], s["EntryIP"]) in allowed for s in row["Servers"]):
            continue
        load = stat["Load"]
        if type(load) in (int, float) and 0 <= load <= 100:
            result.append(
                {"name": row["Name"], "city": row.get("City") or row["ExitCountry"], "load": round(load)}
            )
    if not result:
        raise ValueError("Nenhum dado de carga")
    return sorted(result, key=lambda x: (x["load"], x["name"]))


if __name__ == "__main__":
    try:
        print(json.dumps(measure()))
    except Exception as exc:
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(1)
