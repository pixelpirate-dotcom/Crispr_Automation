"""Converts the downloaded K. phaffii GFF into the two tab-separated
"pseudo-bed" files CCTop.py's --exonsFile/--genesFile expect: chrom, start
(0-based), end, gene_id, gene_name — one for exon features, one for gene
features (see CCTopStandalone/bedInterval.py's loadFile/insert).

Usage: python3 build_gene_beds.py <gff_path> <exons_out> <genes_out>
"""
import sys


def parse_attrs(attrs: str):
    gene_name = ""
    gene_id = ""
    for attr in attrs.split(";"):
        attr = attr.strip()
        if attr.startswith("Name=") or attr.startswith("gene="):
            gene_name = attr.split("=")[1]
        elif attr.startswith("ID=gene-"):
            gene_id = attr.split("=")[1]
        elif attr.startswith("Parent=gene-"):
            gene_id = attr.split("=")[1].replace("gene-", "")
        elif attr.startswith("locus_tag=") and not gene_id:
            gene_id = attr.split("=")[1]
    return gene_id or "NA", gene_name or "NA"


def main(gff_path: str, exons_out: str, genes_out: str) -> None:
    exon_rows = []
    gene_rows = []
    with open(gff_path) as gf:
        for line in gf:
            if line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 9 or parts[2] not in ("gene", "exon"):
                continue
            chrom, start, end = parts[0], int(parts[3]) - 1, int(parts[4])
            gene_id, gene_name = parse_attrs(parts[8])
            row = f"{chrom}\t{start}\t{end}\t{gene_id}\t{gene_name}\n"
            (exon_rows if parts[2] == "exon" else gene_rows).append(row)

    with open(exons_out, "w") as f:
        f.writelines(exon_rows)
    with open(genes_out, "w") as f:
        f.writelines(gene_rows)

    print(f"  + {len(exon_rows)} exons -> {exons_out}")
    print(f"  + {len(gene_rows)} genes -> {genes_out}")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print("Usage: python3 build_gene_beds.py <gff_path> <exons_out> <genes_out>")
        sys.exit(1)
    main(sys.argv[1], sys.argv[2], sys.argv[3])
