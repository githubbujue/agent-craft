from pathlib import Path
import csv,zipfile
def make_csv(path,rows=4,cols=4,field_chars=16):
    with Path(path).open('w',encoding='utf-8',newline='') as f:
        w=csv.writer(f);w.writerow([f'h{i}' for i in range(cols)]);w.writerows([['X'*field_chars]*cols for _ in range(rows)])
def make_zip(path,n=4,size=4096):
    with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for i in range(n):z.writestr(f'word/test{i}.xml','X'*size)
