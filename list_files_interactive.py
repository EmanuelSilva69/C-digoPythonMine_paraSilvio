#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Interactive file lister with 'pegar tudo' default and optional parameters.
- Default behavior: list EVERYTHING in the chosen folder (no filters).
- Then, the user can add parameters step-by-step (extension, glob, regex, size, modified after/before, recursive, hidden).
- Specifically uses input("Digite aqui a data de modificação") for date prompts, as requested.
- Also supports non-interactive CLI (same flags as the previous script).

Run:
  python list_files_interactive.py
"""
from __future__ import annotations

import argparse
import csv
import dataclasses as dc
import fnmatch
import json
import os
import re
import sys
from datetime import datetime
from typing import Iterable, List, Optional

# ----------------------- Utilities -----------------------

SIZE_UNITS = {
    "B": 1,
    "KB": 1024,
    "MB": 1024**2,
    "GB": 1024**3,
    "TB": 1024**4,
}

def parse_size(s: Optional[str]) -> Optional[int]:
    if not s:
        return None
    s = s.strip()
    m = re.fullmatch(r"(?i)\s*(\d+(?:\.\d+)?)\s*([kmgt]?b)?\s*", s)
    if not m:
        raise ValueError(f"Tamanho inválido: {s!r}")
    num = float(m.group(1))
    unit = (m.group(2) or "B").upper()
    if unit not in SIZE_UNITS:
        raise ValueError(f"Unidade inválida: {unit!r}. Use B, KB, MB, GB, TB.")
    return int(num * SIZE_UNITS[unit])

DATE_FORMATS = [
    "%Y-%m-%d",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%dT%H:%M:%S",
]

def parse_datetime(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    last_err = None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError as e:
            last_err = e
    raise ValueError(
        f"Data/Hora inválida: {s!r}. Tente formatos como '2025-08-01' ou '2025-08-01 14:30'."
    ) from last_err

def human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    for unit in ["KB", "MB", "GB", "TB"]:
        n /= 1024.0
        if n < 1024.0:
            return f"{n:.2f} {unit}"
    return f"{n:.2f} PB"

def split_multi(s: Optional[str]) -> List[str]:
    if not s:
        return []
    return [x.strip() for x in re.split(r"[;,]", s) if x.strip()]

# ----------------------- Data model -----------------------

@dc.dataclass
class FileInfo:
    path: str
    name: str
    stem: str
    size: int
    mtime: float

    @property
    def mtime_dt(self) -> datetime:
        return datetime.fromtimestamp(self.mtime)

@dc.dataclass
class Config:
    # default = 'pegar tudo' (sem filtros)
    base_dir: str = ""
    recursive: bool = False
    include_hidden: bool = False

    exts: List[str] = dc.field(default_factory=list)
    name_globs: List[str] = dc.field(default_factory=list)
    name_regex: Optional[re.Pattern] = None

    min_size: Optional[int] = None
    max_size: Optional[int] = None

    modified_after: Optional[datetime] = None
    modified_before: Optional[datetime] = None

    sort_by: str = "name"
    desc: bool = False
    stem: bool = False

# ----------------------- Core logic -----------------------

def iter_files(base_dir: str, recursive: bool, include_hidden: bool) -> Iterable[FileInfo]:
    def should_skip(entry_name: str) -> bool:
        return (not include_hidden) and entry_name.startswith(".")

    if recursive:
        for root, dirs, files in os.walk(base_dir):
            if not include_hidden:
                dirs[:] = [d for d in dirs if not d.startswith(".")]
            for fname in files:
                if should_skip(fname):
                    continue
                fpath = os.path.join(root, fname)
                try:
                    st = os.stat(fpath)
                except (FileNotFoundError, PermissionError):
                    continue
                yield FileInfo(
                    path=fpath,
                    name=fname,
                    stem=os.path.splitext(fname)[0],
                    size=st.st_size,
                    mtime=st.st_mtime,
                )
    else:
        try:
            with os.scandir(base_dir) as it:
                for e in it:
                    if not e.is_file():
                        continue
                    if should_skip(e.name):
                        continue
                    try:
                        st = e.stat()
                    except (FileNotFoundError, PermissionError):
                        continue
                    yield FileInfo(
                        path=e.path,
                        name=e.name,
                        stem=os.path.splitext(e.name)[0],
                        size=st.st_size,
                        mtime=st.st_mtime,
                    )
        except FileNotFoundError:
            raise SystemExit(f"Diretório não encontrado: {base_dir!r}")

def filter_files(files: Iterable[FileInfo], cfg: Config) -> List[FileInfo]:
    exts_norm = [e.lower().lstrip(".") for e in cfg.exts]
    out: List[FileInfo] = []
    for fi in files:
        # ext
        if exts_norm:
            ext = os.path.splitext(fi.name)[1].lower().lstrip(".")
            if ext not in exts_norm:
                continue
        # glob(s): any must match
        if cfg.name_globs:
            if not any(fnmatch.fnmatch(fi.name, g) for g in cfg.name_globs):
                continue
        # regex
        if cfg.name_regex and not cfg.name_regex.search(fi.name):
            continue
        # size
        if cfg.min_size is not None and fi.size < cfg.min_size:
            continue
        if cfg.max_size is not None and fi.size > cfg.max_size:
            continue
        # time
        mdt = fi.mtime_dt
        if cfg.modified_after and mdt < cfg.modified_after:
            continue
        if cfg.modified_before and mdt > cfg.modified_before:
            continue
        out.append(fi)
    return out

def sort_files(files: List[FileInfo], cfg: Config) -> List[FileInfo]:
    key_map = {
        "name": lambda f: f.name.lower(),
        "size": lambda f: f.size,
        "mtime": lambda f: f.mtime,
        "path": lambda f: f.path.lower(),
        "stem": lambda f: f.stem.lower(),
    }
    key = key_map.get(cfg.sort_by)
    if key is None:
        raise SystemExit(f"Campo de ordenação inválido: {cfg.sort_by!r}. Use: {', '.join(key_map)}")
    return sorted(files, key=key, reverse=cfg.desc)

# ----------------------- Output helpers -----------------------

def print_table(files: List[FileInfo], use_stem: bool) -> None:
    if not files:
        print("Nenhum arquivo encontrado com os filtros atuais.")
        return
    cols = ["Name", "Size", "Modified", "Path"]
    rows = []
    for f in files:
        name = f.stem if use_stem else f.name
        rows.append([name, human_size(f.size), f.mtime_dt.strftime("%Y-%m-%d %H:%M:%S"), f.path])
    widths = [len(h) for h in cols]
    for r in rows:
        for i, cell in enumerate(r):
            widths[i] = max(widths[i], len(str(cell)))
    line = "  ".join(h.ljust(widths[i]) for i, h in enumerate(cols))
    sep = "  ".join("-" * widths[i] for i in range(len(cols)))
    print(line)
    print(sep)
    for r in rows:
        print("  ".join(str(r[i]).ljust(widths[i]) for i in range(len(cols))))

def to_json(files: List[FileInfo], use_stem: bool) -> str:
    data = [
        {
            "name": (f.stem if use_stem else f.name),
            "size": f.size,
            "size_hr": human_size(f.size),
            "modified": f.mtime_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "path": f.path,
        }
        for f in files
    ]
    return json.dumps(data, ensure_ascii=False, indent=2)

def write_csv(files: List[FileInfo], out_path: str, use_stem: bool) -> None:
    with open(out_path, "w", newline="", encoding="utf-8") as fp:
        import csv
        w = csv.writer(fp)
        w.writerow(["name", "size", "modified", "path"])
        for f in files:
            name = f.stem if use_stem else f.name
            w.writerow([name, f.size, f.mtime_dt.strftime("%Y-%m-%d %H:%M:%S"), f.path])

# ----------------------- Interactive flow -----------------------

def select_folder_interactive() -> str:
    typed = input("Digite o caminho do diretório (ENTER para selecionar via janela ou usar o atual): ").strip()
    if typed:
        return typed
    # Try GUI dialog
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        selected = filedialog.askdirectory(title="Selecione a pasta")
        if selected:
            return selected
    except Exception:
        pass
    return os.getcwd()

def interactive_add_params(cfg: Config) -> None:
    print("\nConfiguração padrão: TUDO (sem filtros). Você pode adicionar parâmetros abaixo. Pressione ENTER para pular qualquer pergunta.")
    # extensions
    exts = input("Extensões (ex.: jar,py,txt): ").strip()
    if exts:
        cfg.exts = split_multi(exts)
    # glob(s)
    globs = input("Glob de nome (ex.: *.jar ou data_*). Múltiplos separados por vírgula: ").strip()
    if globs:
        cfg.name_globs = split_multi(globs)
    # regex
    rx = input("Regex no nome (ex.: ^(app|lib)-): ").strip()
    if rx:
        try:
            cfg.name_regex = re.compile(rx)
        except re.error as e:
            print(f"Regex inválida ({e}). Ignorando.")
    # sizes
    min_s = input("Tamanho mínimo (ex.: 10KB, 2MB): ").strip()
    if min_s:
        try:
            cfg.min_size = parse_size(min_s)
        except ValueError as e:
            print(e)
    max_s = input("Tamanho máximo (ex.: 5MB): ").strip()
    if max_s:
        try:
            cfg.max_size = parse_size(max_s)
        except ValueError as e:
            print(e)
    # modified-after (uses the exact requested prompt)
    after_str = input("Digite aqui a data de modificação (APÓS). Ex.: 2025-08-01 00:00: ").strip()
    if after_str:
        try:
            cfg.modified_after = parse_datetime(after_str)
        except ValueError as e:
            print(e)
    # modified-before
    before_str = input("Digite aqui a data de modificação (ANTES). Ex.: 2025-08-30 23:59: ").strip()
    if before_str:
        try:
            cfg.modified_before = parse_datetime(before_str)
        except ValueError as e:
            print(e)
    # toggles
    rec = input("Recursivo? [s/N]: ").strip().lower()
    if rec == "s":
        cfg.recursive = True
    hid = input("Incluir ocultos (arquivos iniciando com .)? [s/N]: ").strip().lower()
    if hid == "s":
        cfg.include_hidden = True
    # sort
    sby = input("Ordenar por (name|stem|size|mtime|path) [name]: ").strip().lower() or "name"
    if sby in {"name","stem","size","mtime","path"}:
        cfg.sort_by = sby
    dsc = input("Ordem decrescente? [s/N]: ").strip().lower()
    if dsc == "s":
        cfg.desc = True
    stm = input("Mostrar nome sem extensão (stem)? [s/N]: ").strip().lower()
    if stm == "s":
        cfg.stem = True

def run_and_show(cfg: Config) -> List[FileInfo]:
    files = list(iter_files(cfg.base_dir, recursive=cfg.recursive, include_hidden=cfg.include_hidden))
    files = filter_files(files, cfg)
    files = sort_files(files, cfg)
    print("\n--- RESULTADOS ---")
    print_table(files, use_stem=cfg.stem)
    print(f"\nTotal: {len(files)} arquivo(s).")
    return files

def interactive_loop() -> None:
    cfg = Config()
    cfg.base_dir = select_folder_interactive()
    print(f"\nDiretório selecionado: {cfg.base_dir}")
    print("Modo padrão: listando TUDO (sem filtros).")
    run_and_show(cfg)

    while True:
        print("\n[1] Adicionar/alterar parâmetros")
        print("[2] Exportar (CSV/JSON)")
        print("[3] Trocar diretório")
        print("[0] Sair")
        choice = input("Escolha: ").strip()
        if choice == "1":
            interactive_add_params(cfg)
            run_and_show(cfg)
        elif choice == "2":
            fmt = input("Formato (csv|json): ").strip().lower()
            files = list(iter_files(cfg.base_dir, recursive=cfg.recursive, include_hidden=cfg.include_hidden))
            files = filter_files(files, cfg)
            files = sort_files(files, cfg)
            if fmt == "csv":
                out = input("Caminho do CSV de saída (ex.: arquivos.csv): ").strip() or "arquivos.csv"
                write_csv(files, out, use_stem=cfg.stem)
                print(f"CSV salvo em: {out}")
            elif fmt == "json":
                out = input("Caminho do JSON de saída (ex.: arquivos.json): ").strip() or "arquivos.json"
                with open(out, "w", encoding="utf-8") as f:
                    f.write(to_json(files, use_stem=cfg.stem))
                print(f"JSON salvo em: {out}")
            else:
                print("Formato desconhecido.")
        elif choice == "3":
            cfg.base_dir = select_folder_interactive()
            print(f"Novo diretório: {cfg.base_dir}")
            run_and_show(cfg)
        elif choice == "0":
            print("Encerrando.")
            return
        else:
            print("Opção inválida.")

# ----------------------- CLI (optional) -----------------------

def build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Lista arquivos (interativo por padrão). Use flags para modo não-interativo.")
    p.add_argument("--dir")
    p.add_argument("-r", "--recursive", action="store_true")
    p.add_argument("--include-hidden", action="store_true")

    p.add_argument("--ext")
    p.add_argument("--name-glob", action="append")
    p.add_argument("--name-regex")

    p.add_argument("--min-size")
    p.add_argument("--max-size")

    p.add_argument("--modified-after")
    p.add_argument("--modified-before")

    p.add_argument("--sort-by", default="name", choices=["name","stem","size","mtime","path"])
    p.add_argument("--desc", action="store_true")
    p.add_argument("--stem", action="store_true")

    p.add_argument("--format", choices=["table","json","csv","paths"])
    p.add_argument("--output")
    p.add_argument("--non-interactive", action="store_true", help="Usa apenas os parâmetros CLI e não entra no modo interativo.")
    return p

def cli_main(argv: Optional[List[str]] = None) -> int:
    args = build_argparser().parse_args(argv)
    if not args.non_interactive and len(sys.argv) == 1:
        # No args -> interactive
        interactive_loop()
        return 0

    # Non-interactive path
    cfg = Config()
    cfg.base_dir = args.dir or os.getcwd()
    cfg.recursive = args.recursive
    cfg.include_hidden = args.include_hidden
    cfg.exts = split_multi(args.ext)
    cfg.name_globs = args.name_glob or []
    cfg.name_regex = re.compile(args.name_regex) if args.name_regex else None
    cfg.min_size = parse_size(args.min_size) if args.min_size else None
    cfg.max_size = parse_size(args.max_size) if args.max_size else None
    cfg.modified_after = parse_datetime(args.modified_after) if args.modified_after else None
    cfg.modified_before = parse_datetime(args.modified_before) if args.modified_before else None
    cfg.sort_by = args.sort_by
    cfg.desc = args.desc
    cfg.stem = args.stem

    files = list(iter_files(cfg.base_dir, recursive=cfg.recursive, include_hidden=cfg.include_hidden))
    files = filter_files(files, cfg)
    files = sort_files(files, cfg)

    fmt = args.format or "table"
    if fmt == "table":
        print_table(files, use_stem=cfg.stem)
    elif fmt == "json":
        print(to_json(files, use_stem=cfg.stem))
    elif fmt == "csv":
        out = args.output or "arquivos.csv"
        write_csv(files, out, use_stem=cfg.stem)
        print(f"CSV salvo em: {out}")
    elif fmt == "paths":
        for f in files:
            print(f.path if not cfg.stem else os.path.join(os.path.dirname(f.path), f.stem))
    return 0

if __name__ == "__main__":
    raise SystemExit(cli_main())
