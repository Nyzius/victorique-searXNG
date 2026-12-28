"""Configuração local inicial. Preserva as chaves já criadas."""
from pathlib import Path
import secrets,os
base=Path(__file__).resolve().parent
os.umask(0o077)
for pasta in ['busca/bibliotecas','busca/vetores','busca/acervo','desktop/data','rede/gluetun']:
    (base/pasta).mkdir(exist_ok=True,parents=True)
def criar(nome, conteudo):
    try:
        with (base/nome).open('x') as f: f.write(conteudo)
    except FileExistsError: pass
criar('rede/.env','SEARXNG_SECRET='+secrets.token_hex(32)+'\n')
criar('rede/modo','direct\n')
criar('rede/gluetun/victorique.toml','[[roles]]\nname = "victorique"\nroutes = ["GET /v1/vpn/status", "PUT /v1/vpn/status"]\nauth = "apikey"\napikey = "'+secrets.token_hex(32)+'"\n')
print('Modo:',(base/'rede/modo').read_text().strip())
