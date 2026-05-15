import sys, io, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

text = open('stihl_tarifa_2026.txt', encoding='utf-8', errors='replace').read()
pages = text.split('\f')

# Debug: show first 15 non-empty lines of pages 21, 35, 41
for pg_idx in [20, 34, 40]:
    lines = pages[pg_idx].splitlines()
    print(f"=== Page {pg_idx+1} - first 15 non-empty lines ===")
    count = 0
    for line in lines:
        stripped = line.strip()
        if stripped:
            print(repr(stripped))
            count += 1
        if count >= 15:
            break
    print()
