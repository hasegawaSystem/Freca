from pathlib import Path
from urllib.parse import quote
import hashlib, json, re

root = Path(__file__).resolve().parent

def natural(path):
    return tuple((0, int(x)) if x.isdigit() else (1,x.casefold()) for x in re.split(r'(\d+)', path))

def build():
    cards=[]
    for p in sorted((root/'cards').rglob('*'), key=lambda p:natural(p.relative_to(root).as_posix())):
        if p.is_file() and p.suffix.lower()=='.png':
            digest=hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            cards.append({'name':p.stem,'url':quote(p.relative_to(root).as_posix())+'?v='+digest})
    data=json.dumps({'news':(root/'更新情報.txt').read_text(encoding='utf-8-sig').strip(),'cards':cards},ensure_ascii=False).replace('<','\\u003c')
    (root/'index.html').write_text((root/'index.template.html').read_text(encoding='utf-8').replace('/*DATA*/',data),encoding='utf-8')
    print(f'{len(cards)} 枚のカードを登録しました。')

if __name__=='__main__':
    build()
