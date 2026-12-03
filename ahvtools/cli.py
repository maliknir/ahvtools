"""Command line interface.

Two styles are supported:

1. RVTools-compatible switches, so existing scheduled scripts port with minimal edits:
     ahvtools -s pc.lab.local -u admin -p _AHVPWD1:... -c ExportAll2xlsx -d C:\\Exports -f inv.xlsx
     ahvtools -s pc.lab.local -passthroughAuth -c ExportvInfo2csv -d /tmp

2. Utility subcommands (equivalents of the helper .exe files shipped with RVTools):
     ahvtools gui                        (RVTools.exe without arguments)
     ahvtools merge -input a.xlsx;b.xlsx -output all.xlsx   (RVToolsMergeExcelFiles.exe)
     ahvtools encrypt                    (RVToolsPasswordEncryption.exe)
     ahvtools sendmail ...               (RVToolsSendMail.exe)
     ahvtools mock                       (demo Prism Central, for trying the tool without a lab)
"""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import re
import sys
from pathlib import Path

from . import TOOL_NAME, __version__

EXIT_OK, EXIT_ERROR, EXIT_USAGE = 0, 1, 2

# canonical spelling for case-insensitive single-dash switches (RVTools is case-insensitive)
SWITCHES = ["-s", "-u", "-p", "-c", "-d", "-f", "-passthroughAuth", "-apikey", "-ExcludeCustomAnnotations",
            "-ExcludeTags", "-DBColumnNames", "-GetFileInfo", "-api", "-NoStats", "-VerifySSL", "-NoVerifySSL", "-CACert",
            "-prefs", "-timeout", "-quiet", "-debug", "-dc", "-input", "-output", "-NoSourceColumn",
            "-SMTPserver", "-SMTPport", "-SMTPuser", "-SMTPpassword", "-SMTPtls", "-Mailto", "-Mailfrom",
            "-Mailsubject", "-Attachment", "-port", "-vms", "-clusters", "-noBrowser", "-host"]
_CANON = {s.lower(): s for s in SWITCHES}


def _normalize(argv: list[str]) -> list[str]:
    out = []
    for a in argv:
        if a[:1] in ("\u2013", "\u2014"):  # en/em dash pasted from documentation
            a = "-" + a[1:]
        if a.startswith("-") and not a.startswith("--") and a.lower() in _CANON:
            a = _CANON[a.lower()]
        out.append(a)
    return out


def _say(quiet: bool):
    def p(msg: str):
        if not quiet:
            print(msg, flush=True)
    return p


# ---------------------------------------------------------------- export
def export_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="ahvtools", add_help=False,
        description=f"{TOOL_NAME} {__version__} - RVTools-style inventory export for Nutanix AHV",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""commands (-c):
  ExportAll2xlsx | ExportAll2csv | ExportAll2html | ExportAll2json
  Export<Tab>2xlsx | Export<Tab>2csv | ...   e.g. ExportvInfo2xlsx, ExportvHealth2csv
tabs: vInfo vCPU vMemory vDisk vPartition vNetwork vCD vGPU vSnapshot vNGT vCategory vCluster
      vHost vNIC vSwitch vSubnet vContainer vVolumeGroup vImage vProtection vHealth vSource

other commands: ahvtools gui | merge | encrypt | sendmail | mock   (ahvtools <command> -h)
environment: AHVTOOLS_PASSWORD, AHVTOOLS_API_KEY, AHVTOOLS_HOME""")
    ap.add_argument("-s", dest="server", required=True, help="Prism Central (or Prism Element) FQDN/IP[:port]")
    ap.add_argument("-u", dest="user", help="user name (Prism Viewer role is enough)")
    ap.add_argument("-p", dest="password", help="password, or an encrypted token from 'ahvtools encrypt'")
    ap.add_argument("-passthroughAuth", dest="passthrough", action="store_true",
                    help="authenticate with the API key in AHVTOOLS_API_KEY (no password on the command line)")
    ap.add_argument("-apikey", dest="apikey", help="Prism Central service-account API key (X-ntnx-api-key)")
    ap.add_argument("-c", dest="command", default="ExportAll2xlsx", help="export command (default ExportAll2xlsx)")
    ap.add_argument("-d", dest="directory", default=".", help="output directory (default: current)")
    ap.add_argument("-f", dest="filename", help="output file name (xlsx/html/json); csv uses a file per tab")
    ap.add_argument("-ExcludeCustomAnnotations", dest="ex_annot", action="store_true",
                    help="do not export VM descriptions (Annotation columns)")
    ap.add_argument("-ExcludeTags", dest="ex_tags", action="store_true",
                    help="do not export categories (Categories column, vCategory tab)")
    ap.add_argument("-DBColumnNames", dest="dbcols", action="store_true",
                    help="use database-friendly column names (vm_uuid instead of 'VM UUID')")
    ap.add_argument("-GetFileInfo", dest="fileinfo", action="store_true",
                    help="accepted for RVTools compatibility; the vImage tab is always populated")
    ap.add_argument("-api", dest="api", default="auto", choices=["auto", "v4", "v3", "v2"],
                    help="API to use (default auto: v4, then v3, then Prism Element v2)")
    ap.add_argument("-NoStats", dest="nostats", action="store_true", help="skip live usage stats (faster)")
    ap.add_argument("-CACert", dest="cacert", help="CA bundle (PEM) that signed the Prism certificate")
    ap.add_argument("-NoVerifySSL", dest="noverify", action="store_true",
                    help="do NOT verify the TLS certificate (self-signed lab certs; exposes credentials to MITM)")
    ap.add_argument("-VerifySSL", dest="verify_compat", action="store_true",
                    help=argparse.SUPPRESS)  # verification is the default now; kept so old scripts still run
    ap.add_argument("-prefs", dest="prefs", help="preferences JSON with health-check thresholds")
    ap.add_argument("-timeout", dest="timeout", type=int, default=60, help="HTTP timeout in seconds")
    ap.add_argument("-dc", dest="dc", help="value for the Datacenter column (default: Prism Central name)")
    ap.add_argument("-quiet", dest="quiet", action="store_true")
    ap.add_argument("-debug", dest="debug", action="store_true")
    ap.add_argument("-h", "-help", "--help", action="help", help="show this help")
    ap.add_argument("--version", action="version", version=f"{TOOL_NAME} {__version__}")
    return ap


def resolve_credentials(user, password, apikey, passthrough, interactive=True):
    from .secret import decrypt

    if passthrough and not apikey:
        apikey = os.environ.get("AHVTOOLS_API_KEY")
        if not apikey:
            raise ValueError("-passthroughAuth needs the AHVTOOLS_API_KEY environment variable")
    if apikey:
        return None, None, apikey
    if not user:
        user = os.environ.get("AHVTOOLS_USER")
    if not user:
        raise ValueError("give -u/-p, -apikey or -passthroughAuth")
    if password is None:
        password = os.environ.get("AHVTOOLS_PASSWORD")
    if password is None and interactive and sys.stdin.isatty():
        password = getpass.getpass(f"Password for {user}: ")
    return user, decrypt(password or ""), None


def run_export(args) -> int:
    from .client import ApiError, PrismClient
    from .collect import collect
    from .export import default_filename, write_csv, write_html, write_json, write_xlsx
    from .health import run_checks
    from .prefs import load as load_prefs
    from .tabs import build_tabs, tab_key

    say = _say(args.quiet)
    m = re.fullmatch(r"(?i)export(.+?)2(xlsx|xls|csv|html|json)", args.command or "")
    if not m:
        print(f"Unknown command '{args.command}'. Use ExportAll2xlsx, ExportAll2csv, Export<Tab>2xlsx ...",
              file=sys.stderr)
        return EXIT_USAGE
    what, fmt = m.group(1), m.group(2).lower()
    fmt = "xlsx" if fmt.startswith("xls") else fmt
    only = None
    if what.lower() != "all":
        only = tab_key(what)
        if not only:
            print(f"Unknown tab '{what}'", file=sys.stderr)
            return EXIT_USAGE

    try:
        user, pwd, key = resolve_credentials(args.user, args.password, args.apikey, args.passthrough)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if args.noverify and args.cacert:
        print("Error: -CACert and -NoVerifySSL are mutually exclusive", file=sys.stderr)
        return EXIT_USAGE
    verify = args.cacert or (not args.noverify)
    if not verify:
        print("WARNING: TLS certificate verification is disabled (-NoVerifySSL). Credentials can be "
              "intercepted by anyone able to intercept traffic to this Prism instance.", file=sys.stderr)
    client = PrismClient(args.server, user, pwd, key, verify_ssl=verify, timeout=args.timeout, progress=say)
    try:
        inv = collect(client, api=args.api, with_stats=not args.nostats)
    except ApiError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    prefs = load_prefs(args.prefs)
    health = run_checks(inv, prefs)
    tabs = build_tabs(inv, health, exclude_annotations=args.ex_annot, exclude_tags=args.ex_tags, dc_name=args.dc)
    if only:
        tabs = {only: tabs[only]} if only in tabs else {}

    out_dir = Path(args.directory)
    src, errs = inv["source"], inv["errors"]
    if fmt == "csv":
        files = write_csv(tabs, out_dir, db_columns=args.dbcols)
        say(f"Wrote {len(files)} csv file(s) to {out_dir.resolve()}")
    else:
        name = args.filename or default_filename(src, fmt)
        if not name.lower().endswith("." + fmt):
            name += "." + fmt
        path = out_dir / name
        if fmt == "xlsx":
            write_xlsx(tabs, path, src, db_columns=args.dbcols, errors=errs)
        elif fmt == "html":
            write_html(tabs, path, src, errors=errs)
        else:
            write_json(tabs, path, src, inventory=inv, errors=errs)
        say(f"Wrote {path.resolve()}")
    crit = sum(1 for h in health if h["severity"] == "Critical")
    say(f"vHealth: {len(health)} findings ({crit} critical)")
    return EXIT_OK


# ------------------------------------------------------------- subcommands
def cmd_merge(argv) -> int:
    from .merge import merge_xlsx

    ap = argparse.ArgumentParser(prog="ahvtools merge", description="Merge xlsx exports (like RVToolsMergeExcelFiles)")
    ap.add_argument("-input", required=True, help="input files separated by ';' (or several -input)", action="append")
    ap.add_argument("-output", required=True)
    ap.add_argument("-NoSourceColumn", action="store_true", help="do not add the 'Source file' column")
    a = ap.parse_args(argv)
    files = [f for chunk in a.input for f in chunk.split(";") if f.strip()]
    merge_xlsx(files, a.output, add_source_column=not a.NoSourceColumn)
    return EXIT_OK


def cmd_encrypt(argv) -> int:
    from .secret import encrypt

    ap = argparse.ArgumentParser(prog="ahvtools encrypt",
                                 description="Encrypt a password for use with -p (bound to this machine and user)")
    ap.add_argument("password", nargs="?", help="password (prompted if omitted)")
    a = ap.parse_args(argv)
    pwd = a.password or getpass.getpass("Password to encrypt: ")
    print(encrypt(pwd))
    return EXIT_OK


def cmd_sendmail(argv) -> int:
    import smtplib
    from email.message import EmailMessage

    ap = argparse.ArgumentParser(prog="ahvtools sendmail", description="Mail export files (like RVToolsSendMail)")
    ap.add_argument("-SMTPserver", required=True)
    ap.add_argument("-SMTPport", type=int, default=25)
    ap.add_argument("-SMTPuser")
    ap.add_argument("-SMTPpassword")
    ap.add_argument("-SMTPtls", action="store_true")
    ap.add_argument("-Mailto", required=True, help="recipients separated by ';'")
    ap.add_argument("-Mailfrom", required=True)
    ap.add_argument("-Mailsubject", default=f"{TOOL_NAME} export")
    ap.add_argument("-Attachment", action="append", default=[], help="file to attach (repeatable, or ';'-separated)")
    a = ap.parse_args(_normalize(argv))
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = a.Mailfrom, ", ".join(a.Mailto.split(";")), a.Mailsubject
    files = [f for chunk in a.Attachment for f in chunk.split(";") if f]
    msg.set_content(f"{TOOL_NAME} export attached ({len(files)} file(s)).")
    for f in files:
        p = Path(f)
        msg.add_attachment(p.read_bytes(), maintype="application", subtype="octet-stream", filename=p.name)
    with smtplib.SMTP(a.SMTPserver, a.SMTPport, timeout=60) as s:
        if a.SMTPtls:
            s.starttls()
        if a.SMTPuser:
            from .secret import decrypt
            s.login(a.SMTPuser, decrypt(a.SMTPpassword or os.environ.get("AHVTOOLS_SMTP_PASSWORD", "")))
        s.send_message(msg)
    print(f"Mail sent to {a.Mailto}")
    return EXIT_OK


def cmd_gui(argv) -> int:
    from .gui.server import serve

    ap = argparse.ArgumentParser(prog="ahvtools gui", description="Start the graphical interface (local web UI)")
    ap.add_argument("-port", type=int, default=0, help="port (default: random free port)")
    ap.add_argument("-host", default="127.0.0.1", help="bind address (default 127.0.0.1 = this machine only)")
    ap.add_argument("-noBrowser", action="store_true", help="do not open a browser window")
    a = ap.parse_args(_normalize(argv))
    return serve(a.host, a.port, open_browser=not a.noBrowser)


def cmd_mock(argv) -> int:
    from .mock import run_mock

    ap = argparse.ArgumentParser(prog="ahvtools mock", description="Run a mock Prism Central for demos/tests")
    ap.add_argument("-port", type=int, default=9440)
    ap.add_argument("-api", default="v4", choices=["v4", "v3", "v2"], help="which API generation to emulate")
    ap.add_argument("-vms", type=int, default=240)
    ap.add_argument("-clusters", type=int, default=3)
    a = ap.parse_args(_normalize(argv))
    run_mock(a.port, a.api, a.vms, a.clusters)
    return EXIT_OK


SUBCOMMANDS = {"gui": cmd_gui, "merge": cmd_merge, "encrypt": cmd_encrypt, "sendmail": cmd_sendmail,
               "mock": cmd_mock}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        return cmd_gui([])
    if argv[0].lower() in SUBCOMMANDS:
        return SUBCOMMANDS[argv[0].lower()](argv[1:])
    args = export_parser().parse_args(_normalize(argv))
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.WARNING,
                        format="%(levelname)s %(message)s")
    return run_export(args)
