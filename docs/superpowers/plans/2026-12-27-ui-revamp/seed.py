import os, random, sys, math
from PIL import Image, ImageDraw, ImageFilter
root = sys.argv[1]; random.seed(7)
def mk(p, body): 
    os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(body)
docs = {
 "Documents/Home/Lease agreement - 123 Main St.txt": "Lease agreement between landlord and tenant for 123 Main St. Monthly rent $1,850. Term ends 2027-06-30.",
 "Documents/Home/Duke Energy bill March 2026.txt": "Duke Energy Progress. Amount due $134.50. Due 2026-04-01.",
 "Documents/Home/Home insurance policy 2026.txt": "Homeowners policy. Premium $1,420. Renews 2027-01-15.",
 "Documents/Taxes/2025/W-2 2025.txt": "Wage and tax statement 2025.",
 "Documents/Taxes/2025/1099-INT Ally Bank.txt": "Interest income $412.11",
 "Documents/Taxes/2025/Federal return 2025.txt": "Form 1040 2025",
 "Documents/Car/Registration renewal.txt": "Vehicle registration expires 2027-02-28.",
 "Documents/Car/Oil change receipt.txt": "Receipt total $89.99",
 "Documents/Medical/Dental estimate.txt": "Estimate for crown $1,100",
 "Documents/Receipts/Home Depot receipt.txt": "Home Depot receipt total $54.20",
 "Documents/Receipts/IKEA receipt.txt": "IKEA total $312.00",
 "Documents/Work/Resume 2026.txt": "Resume. Experience. Education.",
 "Documents/Work/Offer letter.txt": "We are pleased to offer you the position.",
 "Inbox/scan_0001.txt": "Lease agreement addendum, pet policy.",
 "Inbox/scan_0002.txt": "Duke Energy Progress bill April 2026 amount $128.40",
 "Inbox/IMG_statement.txt": "Bank statement December 2026",
 "Notes/Garden plan.md": "# Garden\n- tomatoes\n- basil\n",
 "Notes/Packing list.md": "# Packing\n- passport\n",
}
for k, v in docs.items(): mk(os.path.join(root, k), v)
def photo(path, seed):
    r = random.Random(seed); w, h = r.choice([(1200, 900), (900, 1200), (1200, 800)])
    im = Image.new("RGB", (w, h)); px = im.load()
    c1 = tuple(r.randint(30, 230) for _ in range(3)); c2 = tuple(r.randint(30, 230) for _ in range(3))
    for y in range(h):
        t = y / h; row = tuple(int(c1[i] * (1 - t) + c2[i] * t) for i in range(3))
        for x in range(w): px[x, y] = row
    d = ImageDraw.Draw(im)
    for _ in range(6):
        x, y, rad = r.randint(0, w), r.randint(0, h), r.randint(60, 300)
        d.ellipse([x - rad, y - rad, x + rad, y + rad], fill=tuple(r.randint(40, 240) for _ in range(3)))
    im = im.filter(ImageFilter.GaussianBlur(40))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ex = Image.Exif(); 
    dt = f"2026:{r.randint(1,12):02d}:{r.randint(1,28):02d} 1{r.randint(0,9)}:23:11"
    ex[0x0132] = dt; ex[0x010F] = "Apple"; ex[0x0110] = "iPhone 17 Pro"
    im.save(path, quality=80, exif=ex)
    ts = __import__("time").mktime(__import__("time").strptime(dt, "%Y:%m:%d %H:%M:%S")); os.utime(path, (ts, ts))
for i in range(48):
    album = ["Photos/2026/Summer trip", "Photos/2026/Family", "Photos/2026/Garden", "Photos/Phone uploads"][i % 4]
    photo(os.path.join(root, album, f"IMG_{4100+i}.jpg"), i)
