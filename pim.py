"""Запуск локального PIM на Windows. Ключ PostgreSQL хранится в профиле Windows."""
from pathlib import Path
import os
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT/'app'),str(ROOT/'.deps')]


def configure():
    local=Path(os.environ['LOCALAPPDATA'])/'GS-PIM'
    config=local/'postgres-home.txt'
    if config.exists():
        pg=Path(config.read_text(encoding='utf-8-sig').strip())
        binary=pg/'pgsql/bin'
        os.environ['PATH']=str(binary)+os.pathsep+os.environ['PATH']
        command=[str(binary/'pg_ctl.exe'),'-D',str(pg/'data')]
        status=subprocess.run(command+['status'],stdout=subprocess.DEVNULL)
        if status.returncode==3:
            subprocess.run(command+['-l',str(pg/'postgresql.log'),'-w','start'],check=True)
        elif status.returncode:
            raise SystemExit('Проверьте состояние PostgreSQL и путь в postgres-home.txt')
    if 'PIM_DB_PASSWORD' not in os.environ:
        if not (local/'database.key').is_file():
            raise SystemExit('Сначала настройте подключение к gs_pim. См. docs/POSTGRES.md')
        command=r"""$ErrorActionPreference='Stop'
$key=Get-Content -LiteralPath "$env:LOCALAPPDATA\GS-PIM\database.key" -Raw | ConvertTo-SecureString
[Console]::Write([Net.NetworkCredential]::new('', $key).Password)"""
        os.environ['PIM_DB_PASSWORD']=subprocess.check_output(
            ['powershell.exe','-NoProfile','-NonInteractive','-Command',command],text=True,
            env={k:v for k,v in os.environ.items() if k.upper()!='PSMODULEPATH'}).strip()


if __name__=='__main__':
    from ru import ArgumentParser
    from werkzeug.serving import is_running_from_reloader

    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--dev',action='store_true',
                        help='Перезапускать сервер при изменении Python и обновлять страницы панели')
    args=parser.parse_args()
    # Дочерний процесс наследует PATH и подключение, подготовленные при первом запуске.
    if not (args.dev and is_running_from_reloader()):
        configure()
    from admin import run
    run(dev=args.dev)

