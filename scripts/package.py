from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import hashlib
root=Path(__file__).resolve().parents[1]
files="""README.md .gitignore Start.bat Bridge.bat Run.bat Pack.bat Test.bat worker.py
adapters/clients.py adapters/patrol.py adapters/catalog.py adapters/stream.py core/engine.py core/room.py core/artifacts.py docs/GROUP_CHAT_DESIGN.md config/default.json web/index.html web/style.css
web/app.js web/room.js scripts/package.py tests/test_worker.py docs/AGY.md examples/brief.md""".split()
dest=root/'dist/NeonDragonWorker.zip'
dest.parent.mkdir(exist_ok=True)
with ZipFile(dest,'w',ZIP_DEFLATED) as z:
    for item in files:
        src=root/item
        if src.resolve()!=src: raise ValueError(item)
        z.write(src,'NeonDragonWorker/'+item)
print(dest)
print('SHA256',hashlib.sha256(dest.read_bytes()).hexdigest())

