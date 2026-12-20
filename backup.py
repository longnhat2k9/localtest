# Sao lưu CSDL: python backup.py  -> D:\localtest\backup\exam_YYYYmmdd_HHMM.db
import os, sqlite3, time
base = os.path.dirname(os.path.abspath(__file__))
os.makedirs(os.path.join(base, "backup"), exist_ok=True)
dst = os.path.join(base, "backup", time.strftime("exam_%Y%m%d_%H%M.db"))
src = sqlite3.connect(os.path.join(base, "exam.db"))
out = sqlite3.connect(dst)
src.backup(out)
out.close(); src.close()
print("Đã sao lưu:", dst)
