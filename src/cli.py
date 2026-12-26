"""The job-finder command. Opens the localhost Config & Filter Studio by default,
or runs CLI commands (help, version, update, doctor, config, web) and --cli pipeline options
that override YourData/settings.toml for one run. Mistakes are explained cleanly instead of tracebacks."""
import argparse
import difflib
import re
import sys
import textwrap
import traceback

from settings_spec import SETTINGS_SPEC
from updater import PROJECT_DIR, get_app_version_info, warn_if_version_mismatch

COMMANDS = ("help", "version", "update", "doctor", "config", "web")
PROFILE_HELP = "use YourData/user_profile_NAME.toml (or a .toml path) instead of user_profile.toml"
_LEFT_COL = 30
_WRAP_WIDTH = 96


def _format_entry(left: str, desc: str) -> str:
    """Format one backup321-style aligned usage row with wrapped continuation lines."""
    indent = " " * (_LEFT_COL + 2)
    lines = textwrap.wrap(desc, width=max(40, _WRAP_WIDTH - _LEFT_COL - 2)) or [""]
    if len(left) >= _LEFT_COL:
        head = f"  {left}\n{indent}{lines[0]}"
    else:
        head = f"  {left:<{_LEFT_COL}}{lines[0]}"
    tail = [f"{indent}{line}" for line in lines[1:]]
    return "\n".join([head, *tail])


def format_help_text() -> str:
    """Render backup321-style usage text with all commands, options, and examples."""
    info = get_app_version_info(PROJECT_DIR)
    pipeline_rows = [
        ("--profile NAME", PROFILE_HELP),
        ('--websites A,B', 'search only these websites of websites.toml, comma-separated (e.g. "justjoin.it")'),
    ]
    for setting in SETTINGS_SPEC:
        metavar = "N" if setting.kind == "count" else "MODEL"
        pipeline_rows.append((f"{setting.option} {metavar}", f"{setting.help} (settings.toml: {setting.name})"))

    sections = [
        info["display"],
        "Usage: job-finder <command> [options]   (or: job-finder [options])",
        "Opens the localhost Config & Filter Studio by default; use --cli to run the search & AI ranking pipeline (reports in FoundJobs/).",
        "",
        _format_entry("help", "show this list (also: job-finder -h, --help)"),
        _format_entry("version", "show version, git commit/branch, and check for mismatched installs (also: --version)"),
        _format_entry("update [--force] [--dry-run]", "update JobFinder and IntelligentWebScraper to the newest version (or confirm already up to date)"),
        _format_entry("doctor", "check Python, uv, intelligent-web-scraper, AI provider, and YourData/ health"),
        _format_entry("config [list|get|set|reset] [key] [value]", "view, change, or reset settings, websites, search_filters, and criteria weights/modes"),
        _format_entry("web", "open the localhost Config & Filter Studio (default when run with no arguments)"),
        "",
        "Mode & web UI options:",
        _format_entry("-h, --help", "show this list and exit"),
        _format_entry("--version", "show program version, git commit/branch and exit"),
        _format_entry("--cli", "run the CLI scraping & AI ranking pipeline using your current YourData/ files"),
        _format_entry("--web", "open the localhost config & 2-mode filter web UI (default when run with no flags)"),
        _format_entry("--host HOST", "bind host for the localhost web UI (default: 127.0.0.1)"),
        _format_entry("--port PORT", "bind port for the localhost web UI (default: 8765)"),
        _format_entry("--no-browser", "start the web UI without automatically opening a browser tab"),
        "",
        "CLI pipeline options (override YourData/settings.toml for one run):",
        *(_format_entry(opt, desc) for opt, desc in pipeline_rows),
        "",
        "Update options (with `job-finder update`):",
        _format_entry("--dry-run", "check for available updates without changing any files"),
        _format_entry("--force", "reset local git changes to match remote, or force-refresh installed helpers"),
        "",
        "Examples:",
        _format_entry("job-finder", "open the localhost Config & Filter Studio (http://127.0.0.1:8765)"),
        _format_entry("job-finder help", "show this command and option reference"),
        _format_entry("job-finder doctor", "check AI login, scraper CLI, TOML files, and shell completions"),
        _format_entry("job-finder config list", "list all settings, websites, filters, and criteria with overrides marked *"),
        _format_entry("job-finder config set offers_to_scrape 300", "update offers_to_scrape in YourData/settings.toml from terminal"),
        _format_entry("job-finder update --dry-run", "preview incoming JobFinder & IntelligentWebScraper updates"),
        _format_entry("job-finder update", "update JobFinder & IntelligentWebScraper from git"),
        _format_entry("job-finder --port 9000 --no-browser", "start the web UI on port 9000 without opening a browser"),
        _format_entry("job-finder --cli --websites justjoin.it --offers-to-scrape 200", "run a quick CLI search on one board with fewer offers"),
        _format_entry("job-finder --cli --profile cpp", "search with YourData/user_profile_cpp.toml; its report's name ends in _cpp"),
        "",
        "Profile: YourData/user_profile.toml (or --profile NAME)  |  Settings: YourData/settings.toml  |  Websites: YourData/websites.toml  |  Reports: FoundJobs/",
    ]
    return "\n".join(sections) + "\n"


def _version():
    info = get_app_version_info(PROJECT_DIR)
    if info["version"] == "0.0.0":
        return "(not installed: run install.ps1 / install.sh)"
    meta = [p for p in (info["commit"], info["branch"]) if p]
    return f"v{info['version']}" + (f" ({', '.join(meta)})" if meta else "")


class Parser(argparse.ArgumentParser):
    def format_help(self):
        return format_help_text()

    def format_usage(self):
        return "Usage: job-finder <command> [options]   (or: job-finder [options])\n"

    def error(self, message):
        hint = ""
        options = [o for action in self._actions for o in action.option_strings if o.startswith("--")]
        if "unrecognized" in message:
            for typed in re.findall(r"(--?[\w-]+)", message.split(":", 1)[-1]):
                close = difflib.get_close_matches(typed.split("=")[0], options, n=1, cutoff=0.6)
                if close:
                    hint += f"\n  did you mean {close[0]} instead of {typed}?"
            if not hint:
                hint = (
                    "\n  job-finder takes commands (help, version, update, doctor, config, web) "
                    "or --options with their values, e.g. --offers-to-scrape 200"
                )
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {message}{hint}\nRun '{self.prog} --help' to see every option. (Also: '{self.prog} help')\n")


def _count(text):
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be a whole number, 1 or more (got {text!r})")
    return value


def _names(text):
    names = [name.strip() for name in text.split(",")]
    if not all(names):
        raise argparse.ArgumentTypeError(f'must be website addresses separated by commas, e.g. "bulldogjob.pl,justjoin.it" (got {text!r})')
    return names


def _text(text):
    if not text.strip():
        raise argparse.ArgumentTypeError("must not be empty")
    return text.strip()


def build_parser():
    parser = Parser(
        prog="job-finder",
        description="Opens the localhost JobFinder Config & Filter Studio by default, or runs the CLI job-search pipeline.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,          # "--offers" must not quietly mean one of several options
    )
    parser.add_argument("--version", action="version", version=f"job-finder {_version()}",
                        help="show program version and exit")

    mode_group = parser.add_argument_group("mode options")
    mode_group.add_argument("--cli", action="store_true",
                            help="run the CLI scraping & AI ranking pipeline using your current YourData/ files")
    mode_group.add_argument("--web", action="store_true",
                            help="open the localhost config & 2-mode filter web UI (default when run with no flags)")

    web_group = parser.add_argument_group("web UI options")
    web_group.add_argument("--host", default=None, metavar="HOST",
                           help="bind host for the localhost web UI (default: 127.0.0.1)")
    web_group.add_argument("--port", type=_count, default=None, metavar="PORT",
                           help="bind port for the localhost web UI (default: 8765)")
    web_group.add_argument("--no-browser", action="store_true",
                           help="start the web UI without automatically opening a browser tab")

    update_group = parser.add_argument_group("update options")
    update_group.add_argument("--dry-run", action="store_true",
                              help="preview updates without modifying any files (with update)")
    update_group.add_argument("--force", action="store_true",
                              help="overwrite local git changes or force helper refresh (with update)")

    cli_group = parser.add_argument_group("CLI pipeline options (override YourData/settings.toml for one run)")
    cli_group.add_argument("--profile", type=_text, metavar="NAME", help=PROFILE_HELP)
    cli_group.add_argument("--websites", type=_names, metavar="A,B",
                           help='search only these websites of websites.toml, comma-separated (e.g. "justjoin.it")')
    kinds = {"count": (_count, "N"), "text": (_text, "MODEL")}
    for setting in SETTINGS_SPEC:
        convert, metavar = kinds[setting.kind]
        cli_group.add_argument(setting.option, type=convert, metavar=metavar, dest=setting.name,
                               help=f"{setting.help} (settings.toml: {setting.name})")
    return parser


def _utf8_console():
    """Windows consoles default to a legacy code page that turns Polish letters into '?'."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def _in_step(job_finder):
    current = job_finder.CURRENT
    return f" in step {current['step']}/{job_finder.STEPS} ({current['text']})" if current["step"] else ""


def _extract_command(raw_argv: list[str]) -> tuple[str | None, list[str]]:
    if raw_argv and not raw_argv[0].startswith("-"):
        candidate = raw_argv[0].lower()
        if candidate in COMMANDS:
            rest = raw_argv[1:]
            return candidate, (["--web", *rest] if candidate == "web" else rest)
    return None, raw_argv


def _handle_config_command(parser: argparse.ArgumentParser, raw_argv: list[str]) -> int:
    flag_args = [arg for arg in raw_argv if arg.startswith("-")]
    pos_args = [arg for arg in raw_argv if not arg.startswith("-")]
    flag_parsed = vars(parser.parse_args(flag_args))
    if _has_non_config_flags(flag_parsed):
        parser.error("config cannot be combined with --cli, --web, update, or search options")
    if len(pos_args) > 3:
        parser.error("config takes at most 3 arguments: [list|get|set|reset] [key] [value]")
    from config_cli import run_config

    return run_config(
        pos_args[0] if len(pos_args) >= 1 else None,
        pos_args[1] if len(pos_args) >= 2 else None,
        pos_args[2] if len(pos_args) >= 3 else None,
    )


def _has_non_config_flags(parsed: dict) -> bool:
    keys = ("cli", "web", "dry_run", "force", "no_browser", "websites", "profile")
    return (
        any(parsed[k] for k in keys)
        or parsed["host"] is not None
        or parsed["port"] is not None
        or any(parsed[s.name] is not None for s in SETTINGS_SPEC)
    )


def _mode_flags(args: dict) -> tuple[bool, bool, bool]:
    has_pipeline = bool(args["websites"] or args["profile"]) or any(args[s.name] is not None for s in SETTINGS_SPEC)
    has_web = args["host"] is not None or args["port"] is not None or args["no_browser"]
    has_update = bool(args["dry_run"] or args["force"])
    return has_pipeline, has_web, has_update


def _dispatch_subcommand(command: str, parser: argparse.ArgumentParser, args: dict) -> int:
    has_pipeline, has_web, has_update = _mode_flags(args)
    if command in ("version", "doctor"):
        if args["cli"] or args["web"] or has_web or has_pipeline or has_update:
            parser.error(f"{command} cannot be combined with other mode or search options")
        if command == "version":
            from updater import show_version
            return show_version(PROJECT_DIR)
        from doctor import run_doctor
        return run_doctor(PROJECT_DIR)
    if args["cli"] or args["web"] or has_web or has_pipeline:
        parser.error("update cannot be combined with --cli, --web, or search/web UI options")
    from updater import run_update
    return run_update(PROJECT_DIR, dry_run=args["dry_run"], force=args["force"])


def _validate_mode_flags(parser: argparse.ArgumentParser, args: dict) -> bool:
    has_pipeline, has_web, has_update = _mode_flags(args)
    conflicts = (
        (has_update, "--dry-run and --force can only be used with 'job-finder update'"),
        (args["cli"] and args["web"], "--cli and --web cannot be used together"),
        (args["web"] and has_pipeline, "--web cannot be combined with CLI search options (use --cli instead)"),
        (args["cli"] and has_web, "--host, --port and --no-browser are web UI options and cannot be used with --cli"),
        (has_pipeline and has_web, "--host, --port and --no-browser cannot be combined with CLI search options"),
    )
    for bad, msg in conflicts:
        if bad:
            parser.error(msg)
    return bool(args["cli"] or has_pipeline)


def _apply_cli_overrides(parser: argparse.ArgumentParser, args: dict, configuration) -> None:
    overrides = {s.keys: args[s.name] for s in SETTINGS_SPEC if args[s.name] is not None}
    if found := configuration.apply_overrides(overrides):
        given = ", ".join(s.option for s in SETTINGS_SPEC if s.keys in overrides)
        parser.error(f"with {given}: " + "; ".join(found))
    if args["websites"] and (found := configuration.select_websites(args["websites"])):
        parser.error("with --websites: " + "; ".join(found))
    if args["profile"] and (found := configuration.select_profile(args["profile"])):
        parser.error("with --profile: " + "; ".join(found))
    if overrides or args["websites"] or args["profile"]:
        chosen = [f"profile = {configuration.USER_PROFILE}"] if args["profile"] else []
        chosen += [f"{s.name} = {args[s.name]}" for s in SETTINGS_SPEC if s.keys in overrides]
        if args["websites"]:
            chosen.append("websites = " + ", ".join(configuration.WEBSITES))
        print("[INFO] For this run: " + ", ".join(chosen))


def _run_cli_pipeline(parser: argparse.ArgumentParser, args: dict) -> int:
    import configuration  # only now: it reads settings.toml, which --help must not need

    _apply_cli_overrides(parser, args, configuration)
    import main as job_finder  # after the overrides, so every step sees them
    from checkpoint import CheckpointAbort

    job_finder.CURRENT.update(step=0, text="")
    try:
        job_finder.full_pipeline()
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    except CheckpointAbort as e:
        print(f"Saved search checkpoint ({e.checkpoint_path.name}): {e.checkpoint_path}")
        print(f"\n[STOPPED] Search ended{_in_step(job_finder)}: {e}", file=sys.stderr)
        return 1
    except RuntimeError as e:  # the scraper or the AI failed: say what, not where
        print(f"\njob-finder: error{_in_step(job_finder)}: {e}", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 - top-level crash reporter prints traceback
        print(f"\njob-finder: bug{_in_step(job_finder)}, please report it:", file=sys.stderr)
        traceback.print_exc()
        return 1
    return 0


def main(argv=None):
    _utf8_console()
    command, raw_argv = _extract_command(list(sys.argv[1:] if argv is None else argv))
    parser = build_parser()
    if command == "help":
        parser.parse_args([arg for arg in raw_argv if arg.startswith("-")])
        print(format_help_text(), end="")
        return 0
    if command == "config":
        return _handle_config_command(parser, raw_argv)

    args = vars(parser.parse_args(raw_argv))
    if command in ("version", "doctor", "update"):
        return _dispatch_subcommand(command, parser, args)

    run_cli_mode = _validate_mode_flags(parser, args)
    warn_if_version_mismatch(PROJECT_DIR)
    if not run_cli_mode:
        import web_ui

        return web_ui.serve(
            host=args["host"] or "127.0.0.1",
            port=args["port"] or 8765,
            open_browser=not args["no_browser"],
        )
    return _run_cli_pipeline(parser, args)


if __name__ == "__main__":
    raise SystemExit(main())
