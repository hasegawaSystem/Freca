from pathlib import Path
from urllib.parse import quote
from datetime import datetime
import hashlib, json, re, shutil, os

root = Path(__file__).resolve().parent
cards_dir = root / 'cards'
updates = cards_dir / '更新'
archive = root / 'update_history'
state_path = root / 'update_state.json'

def natural(s):
    return tuple((0,int(x)) if x.isdigit() else (1,x.casefold()) for x in re.split(r'(\d+)',s))

def scan(folder, exclude=None):
    result = {}
    for p in sorted(folder.rglob('*'), key=lambda p:natural(p.as_posix())):
        if p.is_file() and p.suffix.lower()=='.png' and not p.is_symlink() and (exclude is None or exclude not in p.parents):
            result[p.relative_to(folder).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result

def url(p, digest):
    return quote(p.relative_to(root).as_posix())+'?v='+digest[:16]

def write_atomic(path, text):
    tmp = path.with_name(path.name+'.tmp')
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp,path)

def build(fix=False):
    template=(root/'index.template.html').read_text(encoding='utf-8')
    if template.count('/*DATA*/') != 1: raise ValueError('HTMLひな形が対応版ではありません。')
    news=(root/'更新情報.txt').read_text(encoding='utf-8-sig').strip()
    cards_dir.mkdir(exist_ok=True); updates.mkdir(exist_ok=True); archive.mkdir(exist_ok=True)
    current=scan(cards_dir, updates); staged=scan(updates)
    old=json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else None
    prev=old['cards'] if old else current
    prior_stage=old['staged'] if old else {}
    history=old['history'] if old else []
    news_changed=not old or news!=old['news']
    manual={k:v for k,v in staged.items() if prior_stage.get(k)!=v}
    # 同名は Windows のファイル名比較に合わせる。
    def namekey(k): return Path(k).name.casefold()
    def index_names(items):
        result={}
        for k in items: result.setdefault(namekey(k),[]).append(k)
        return result
    targets=index_names(current)
    prior_names=index_names(prev)
    incoming=index_names(manual)
    # 曖昧な上書きや新規カードの配置忘れは、変更前に停止する。
    for name, paths in incoming.items():
        if len(paths)!=1:
            raise ValueError('更新フォルダ内に同名画像が複数あります: '+str(paths))
        matches=targets.get(name,[])
        if len(matches)!=1:
            raise ValueError('通常フォルダに同名画像を1枚だけ配置してください: '+paths[0]+' / '+str(matches))
    # 通常一覧に同名カードを二重掲載しない。自動削除はしない。
    for name, paths in targets.items():
        if len(paths)>1:
            raise ValueError('通常フォルダに同名画像が複数あります: '+str(paths))
    if fix:
        if not old or not history:
            raise ValueError('修正できる更新履歴がありません。')
        # 最新履歴への追加も許可する。削除・移動は通常更新で扱う。
        if set(prev) - set(current):
            raise ValueError('カードの削除・移動があります。通常更新を使用してください。')
        affected = {namekey(k) for k,d in current.items() if prev.get(k)!=d} | set(incoming)
        # 同時に通常フォルダと更新フォルダを別々に修正した場合は停止。
        for k,d in manual.items():
            target=targets[namekey(k)][0]
            if current[target] != prev.get(target) and current[target] != d:
                raise ValueError('通常フォルダと更新フォルダの修正画像が異なります: '+k)
        # 既存履歴の画像を再構成できることを先に確認する。
        for item in history[0]['cards']:
            if item['file'].casefold() not in affected and not (archive/(item['digest']+'.png')).is_file():
                raise FileNotFoundError('履歴画像がありません: '+item['file'])
        if news_changed:
            raise ValueError('修正モードでは更新情報.txtを前回と同じ内容にしてください。')
    # 新しく投入された更新画像だけを適用。前回の残りで巻き戻さない。
    for k,d in manual.items():
        dst=cards_dir/targets[namekey(k)][0]
        if current[targets[namekey(k)][0]]!=d:
            tmp=dst.with_name(dst.name+'.tmp')
            shutil.copyfile(updates/k,tmp)
            os.replace(tmp,dst)
    current=scan(cards_dir,updates)
    changed=current!=prev
    entries={}
    for k,d in current.items():
        if prev.get(k)!=d:
            if k not in prev and any(namekey(x)==namekey(k) and v==d for x,v in prev.items()): continue
            entries[k]=(cards_dir/k,d,'効果調整' if namekey(k) in prior_names else '新規追加')
    for k,d in manual.items():
        target=targets[namekey(k)][0]
        # 初回は過去の存在有無を判断できないため既存扱い。
        entries[target]=(cards_dir/target,d,'効果調整' if namekey(k) in prior_names else '新規追加')
    if fix:
        event = history[0]
        latest_items = {item['file'].casefold(): item for item in event['cards']}
        for name in sorted(affected, key=natural):
            target = targets[name][0]
            src = cards_dir/target
            d = current[target]
            dst = archive/(d+'.png')
            if not dst.exists(): shutil.copyfile(src,dst)
            if name in latest_items:
                latest_items[name].update(url=url(dst,d),digest=d)
            else:
                label = '効果調整' if name in prior_names else '新規追加'
                event['cards'].append({'name':src.stem,'url':url(dst,d),'label':label,'file':src.name,'digest':d})
        if affected:
            for k in staged: (updates/k).unlink()
            for item in event['cards']:
                shutil.copyfile(archive/(item['digest']+'.png'),updates/item['file'])
    elif not old or changed or manual or news_changed:
        now=datetime.now().astimezone()
        event={'date':now.strftime('%Y/%m/%d %H:%M'),'news':news,'cards':[]}
        # 履歴は内容ハッシュで保存。同じ画像は再利用する。
        for k,(src,d,label) in sorted(entries.items(),key=lambda pair:natural(pair[0])):
            dst=archive/(d+'.png')
            if not dst.exists(): shutil.copyfile(src,dst)
            event['cards'].append({'name':src.stem,'url':url(dst,d),'label':label,'file':src.name,'digest':d})
        # 更新があったときだけ、古い更新画像を消して今回分を再構成する。
        # 手動画像は先に履歴にコピー済みなので失われない。
        if changed or manual:
            for k in staged: (updates/k).unlink()
            for i,item in enumerate(event['cards']):
                dst=updates/item['file']
                if dst.exists(): dst=updates/str(i+1)/item['file']; dst.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(archive/(item['digest']+'.png'),dst)
        history=[event]+history
    data={'news':news,'history':history,'cards':[{'name':Path(k).stem,'url':url(cards_dir/k,d)} for k,d in current.items()]}
    payload=json.dumps(data,ensure_ascii=False).replace('<','\\u003c')
    write_atomic(root/'index.html',template.replace('/*DATA*/',payload))
    write_atomic(state_path,json.dumps({'cards':current,'staged':scan(updates),'news':news,'history':history},ensure_ascii=False,indent=2))
    print(f'{len(current)} 枚のカード / 更新履歴 {len(history)} 件。今回の更新カード {len(entries)} 枚。')
    if fix: print('修正モード：最新履歴を修正・追記しました。履歴件数・日時・既存ラベルは維持します。')
    elif not old: print('初回の基準を保存しました。次回から画像変更を自動検出します。')
    elif not (changed or manual or news_changed): print('変更なし：更新フォルダと履歴はそのままです。')

def choose_mode():
    print('=== フレカ カード一覧更新 ===')
    print('1: 通常更新（新しい更新履歴を追加）')
    print('2: 修正モード（最新の更新履歴を修正・追記）')
    print('0: キャンセル')
    while True:
        choice = input('番号を入力してください [1/2/0]: ').strip()
        if choice in ('1', '2', '0'):
            return choice
        print('1、2、0 のいずれかを入力してください。')


def main():
    import argparse, sys, traceback
    try:
        parser = argparse.ArgumentParser(description='フレカ カード一覧更新')
        modes = parser.add_mutually_exclusive_group()
        modes.add_argument('--fix', action='store_true', help='最新の更新履歴を修正')
        modes.add_argument('--normal', action='store_true', help='通常更新')
        args = parser.parse_args()
        interactive = not (args.fix or args.normal)
        mode = choose_mode() if interactive else ('2' if args.fix else '1')
        if mode == '0':
            print('キャンセルしました。ファイルは変更していません。')
            return 0
        build(fix=(mode == '2'))
        print('処理が正常に完了しました。')
        return 0
    except (EOFError, KeyboardInterrupt):
        print('処理を中断しました。')
        return 1
    except Exception as exc:
        print('\n=== エラーが発生しました ===')
        print(f'{type(exc).__name__}: {exc}')
        print('\n--- エラー詳細（Traceback） ---')
        traceback.print_exc(file=sys.stdout)
        print('--- エラー詳細ここまで ---')
        print('処理に失敗しました。一部のファイルが変更済みの可能性があります。')
        return 1
    finally:
        print()
        try:
            input('Enter キーで終了します。')
        except (EOFError, KeyboardInterrupt):
            pass


if __name__ == '__main__':
    raise SystemExit(main())
