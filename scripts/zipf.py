"""Produce a logarithmic comparison plot and compact frequency statistics."""
import math
from pathlib import Path


def main():
    samples, singletons, total = [], 0, 0
    with open("data/zipf.tsv") as src:
        next(src)
        last = 0
        for line in src:
            r, word, cf, df, ideal = line.split()
            r, cf = int(r), int(cf)
            if r == 1:
                first = cf
            if r != last + 1 or (last and cf > previous):
                raise ValueError(f"Bad rank {r}")
            last, previous = r, cf
            singletons += cf == 1
            total += cf
            if not samples or r >= 1.015 * samples[-1][0]:
                samples.append((r, cf))
    samples.append((r, cf))
    print(f"V={last} N={total} f1={first} singletons={singletons}")
    if f"tokens={total} " not in Path("results/build.txt").read_text():
        raise ValueError("Frequency sum differs from the number of tokens")

    def x(v):
        return 84 + 622 * math.log10(v) / 6

    def y(v):
        return 316 - 279 * math.log10(v) / 7.3

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="760" height="370" viewBox="0 0 760 370">',
           '<rect width="760" height="370" fill="#ffffff"/>',
           '<g font-family="DejaVu Sans" font-size="13" fill="#284252">',
           '<text x="12" y="17">Частота</text><text x="670" y="361">Ранг</text>']
    for i, label in enumerate(["1","10","100","1 тыс.","10 тыс.","100 тыс.","1 млн","10 млн"]):
        yy, xx = y(10**i), x(10**i)
        svg.append(f'<path d="M84 {yy:.1f}H706" stroke="#dce6eb"/>')
        svg.append(f'<text x="74" y="{yy+4:.1f}" text-anchor="end">{label}</text>')
        if i < 7:
            svg.append(f'<path d="M{xx:.1f} 37V316" stroke="#dce6eb"/>')
            svg.append(f'<text x="{xx:.1f}" y="338" text-anchor="middle">{label}</text>')
    svg += ['<path d="M290 13h32" stroke="#056e68" stroke-width="3"/>',
            '<text x="330" y="17">Корпус</text>',
            '<path d="M417 13h32" stroke="#b53f1b" stroke-width="3" stroke-dasharray="6 4"/>',
            '<text x="458" y="17">Закон Ципфа, f(1) / r</text>']
    points = " ".join(f"{x(rank):.1f},{y(count):.1f}" for rank, count in samples)
    svg += [f'<polyline points="{points}" stroke="#056e68" stroke-width="2.8" fill="none"/>',
            f'<path d="M84 {y(first):.1f}L{x(last):.1f} {y(first/last):.1f}" '
            'stroke="#b53f1b" stroke-width="2.5" stroke-dasharray="6 4"/>', '</g></svg>']
    Path("results/zipf.svg").write_text("\n".join(svg) + "\n")


if __name__ == "__main__":
    main()
