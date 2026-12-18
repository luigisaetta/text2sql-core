"""
Author: L. Saetta
Date last modified: 2026-12-18
License: MIT
Description: Preflight checks: verify the configuration, the databases and the models, one by one.

Each requirement is printed on its own line, with a green check, a red cross or a yellow
warning. The checks run in order: files, config.toml, .env, settings, databases, models.
Database and model checks need a valid configuration and are skipped with --offline.
Secrets are never printed: their values are masked in every message.
"""

from __future__ import annotations

import configparser
import os
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

import oracledb

from .config import (
    OCI_REGION,
    PROVIDERS,
    DBSettings,
    ModelSettings,
    Settings,
    check_known_keys,
    embedding_api,
    model_settings_from_dict,
    provider_choice,
    safe_identifier,
    settings_from_dict,
)
from .db import connect
from .factory import make_embedder, make_llm
from .llm import Embedder, LLMClient, create_openai_client
from .prompts import PREFLIGHT_PROMPT
from .store import store_table_names

PASS = "pass"
FAIL = "fail"
WARN = "warn"

# symbol and ANSI color code of each status
_SYMBOLS = {PASS: ("✔", "32"), FAIL: ("✘", "31"), WARN: ("!", "33")}

# system privileges that a read-only data user may have
READ_ONLY_PRIVILEGES = {
    "CREATE SESSION",
    "SELECT ANY TABLE",
    "READ ANY TABLE",
    "SELECT ANY DICTIONARY",
    "SELECT ANY SEQUENCE",
}

# system privileges the store user needs to create the index tables (t2sql init-store)
STORE_CREATE_PRIVILEGES = ("CREATE TABLE", "CREATE SEQUENCE")

# object privileges that allow changing data or objects
WRITE_OBJECT_PRIVILEGES = ("INSERT", "UPDATE", "DELETE", "ALTER", "INDEX")

# environment variables whose values must never appear in the output
SECRET_VARIABLES = (
    "T2S_DATA_DB_PASSWORD",
    "T2S_DATA_DB_WALLET_PASSWORD",
    "T2S_STORE_DB_PASSWORD",
    "T2S_STORE_DB_WALLET_PASSWORD",
    "T2S_API_KEY",
)

# where user_principal reads the OCI key (the default of the OCI SDK)
OCI_CONFIG_FILE = Path("~/.oci/config")


@dataclass(frozen=True)
class CheckResult:
    """The outcome of one check."""

    status: str  # PASS, FAIL or WARN
    name: str
    detail: str = ""


class Report:
    """Collects the check results and prints each one as soon as it is known."""

    def __init__(self, out: TextIO, color: bool = False, secrets: list[str] | None = None):
        """Create the report.

        Args:
            out: Where to print.
            color: Use ANSI colors.
            secrets: Values to mask if they appear in a message.
        """
        self.out = out
        self.color = color
        self.secrets = [s for s in (secrets or []) if s]
        self.results: list[CheckResult] = []

    def section(self, title: str) -> None:
        """Print a section title.

        Args:
            title: The title.
        """
        print(f"\n{title}", file=self.out)

    def note(self, text: str) -> None:
        """Print an indented note that is not a check.

        Args:
            text: The note.
        """
        print(f"  {text}", file=self.out)

    def add(self, status: str, name: str, detail: str = "") -> bool:
        """Record and print a check result.

        Args:
            status: PASS, FAIL or WARN.
            name: What is checked.
            detail: Value found, or how to fix the problem.

        Returns:
            True if the check passed.
        """
        result = CheckResult(status, name, self._mask(detail))
        self.results.append(result)
        symbol, color_code = _SYMBOLS[status]
        if self.color:
            symbol = f"\033[{color_code}m{symbol}\033[0m"
        line = f"  {symbol} {result.name}"
        if result.detail:
            line += f": {result.detail}"
        print(line, file=self.out)
        return status == PASS

    def count(self, status: str) -> int:
        """Count the results with a given status.

        Args:
            status: PASS, FAIL or WARN.

        Returns:
            The number of results.
        """
        return sum(1 for result in self.results if result.status == status)

    def print_summary(self) -> None:
        """Print the totals and the final verdict."""
        failed = self.count(FAIL)
        print(
            f"\n{self.count(PASS)} passed, {failed} failed, {self.count(WARN)} warnings.",
            file=self.out,
        )
        if failed:
            print("Fix the failed checks and run the preflight again.", file=self.out)
        else:
            print("Ready.", file=self.out)

    def _mask(self, text: str) -> str:
        """Replace the secret values found in a message.

        Args:
            text: The message.

        Returns:
            The message with every secret replaced by ***.
        """
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return text


def run_preflight(
    config_file: Path,
    env_file: Path,
    environment: dict[str, str | None],
    out: TextIO,
    offline: bool = False,
    color: bool | None = None,
) -> int:
    """Run all the checks and print one line per requirement.

    Args:
        config_file: The configuration file (see config.config_path).
        env_file: The .env file (already loaded in the environment by the caller).
        environment: The output of config.read_environment().
        out: Where to print.
        offline: Skip the database and model checks. Otherwise the models are checked
            whenever their settings are complete, even if the databases are not.
        color: Use ANSI colors; None = only on a terminal, unless NO_COLOR is set.

    Returns:
        0 if no check failed (warnings allowed), 1 otherwise.
    """
    if color is None:
        color = out.isatty() and not os.environ.get("NO_COLOR")
    secrets = [environment.get(name) or "" for name in SECRET_VARIABLES]
    report = Report(out, color, secrets)

    data = check_files(report, config_file, env_file)
    if data is not None:
        check_config(report, data)
    check_environment(report, environment, provider_choice(_section(data, "provider")))
    models, settings = check_settings(report, data, environment)

    if offline:
        report.section("Database and models")
        report.note("skipped (--offline)")
    else:
        index_dimension = None
        if settings is None:
            report.section("Database")
            report.note("skipped: fix the settings first")
        else:
            index_dimension = check_databases(report, settings)
        # the models need only their own settings: check them even without a database
        if models is None:
            report.section("Models")
            report.note("skipped: fix the model settings first")
        else:
            check_models(report, models, index_dimension)

    report.print_summary()
    return 1 if report.count(FAIL) else 0


# ------------------------------------------------------------------ configuration
def check_files(report: Report, config_file: Path, env_file: Path) -> dict | None:
    """Check that the configuration files exist and that config.toml can be parsed.

    Args:
        report: The report.
        config_file: The configuration file.
        env_file: The .env file.

    Returns:
        The parsed configuration, or None if it is missing or invalid.
    """
    report.section("Files")
    if env_file.is_file():
        report.add(PASS, ".env file", str(env_file))
    else:
        report.add(WARN, ".env file", "not found: the values must come from the environment")

    if not config_file.is_file():
        report.add(FAIL, "configuration file", f"{config_file} does not exist")
        return None
    report.add(PASS, "configuration file", str(config_file))

    try:
        with config_file.open("rb") as file:
            data = tomllib.load(file)
    except tomllib.TOMLDecodeError as e:
        report.add(FAIL, "TOML syntax", str(e))
        return None
    report.add(PASS, "TOML syntax", "valid")
    return data


def check_config(report: Report, data: dict) -> None:
    """Check the values of config.toml, one by one.

    Args:
        report: The report.
        data: The parsed configuration.
    """
    report.section("config.toml")
    try:
        check_known_keys(data)
        report.add(PASS, "sections and keys", "all known")
    except ValueError as e:
        report.add(FAIL, "sections and keys", str(e))

    check_provider(report, _section(data, "provider"))

    llm = _section(data, "llm")
    embeddings = _section(data, "embeddings")
    _check_set(report, "[llm] model", llm.get("model"), "add the id of the LLM")
    _check_set(
        report,
        "[embeddings] model",
        embeddings.get("model"),
        "add the id of the embedding model",
    )

    index = _section(data, "index")
    _check_identifier(report, "[index] table_prefix", _text(index.get("table_prefix")) or "T2S_")
    owner = _text(index.get("schema_owner"))
    if owner:
        _check_identifier(report, "[index] schema_owner", owner)
    else:
        report.add(PASS, "[index] schema_owner", "empty: the schema of the data DB user is used")


def check_provider(report: Report, section: dict, oci_config_file: Path = OCI_CONFIG_FILE) -> None:
    """Check the provider, the authentication mode and what the mode needs.

    Args:
        report: The report.
        section: The [provider] section of config.toml.
        oci_config_file: The OCI configuration file (replaced in the tests).
    """
    name, auth = provider_choice(section)
    if name not in PROVIDERS:
        report.add(FAIL, "[provider] name", f"{name!r}: use one of {', '.join(PROVIDERS)}")
        return
    report.add(PASS, "[provider] name", name)

    if auth not in PROVIDERS[name]:
        allowed = ", ".join(PROVIDERS[name])
        report.add(FAIL, "[provider] auth", f"{auth!r}: {name} allows {allowed}")
        return
    if auth in ("resource_principal", "instance_principal"):
        report.add(PASS, "[provider] auth", f"{auth}: the OCI policies must allow it")
    else:
        report.add(PASS, "[provider] auth", auth)

    if name == "oci":
        region = _text(section.get("region"))
        if not region:
            report.add(FAIL, "[provider] region", "missing: add the OCI region")
        elif OCI_REGION.match(region):
            report.add(PASS, "[provider] region", region)
        else:
            report.add(FAIL, "[provider] region", f"{region!r} is not an OCI region")
    if auth == "user_principal":
        profile = _text(section.get("profile")) or "DEFAULT"
        check_oci_profile(report, profile, oci_config_file.expanduser())


def check_oci_profile(report: Report, profile: str, config_file: Path) -> None:
    """Check that the OCI configuration file has the profile used by user_principal.

    Args:
        report: The report.
        profile: The profile name.
        config_file: The OCI configuration file.
    """
    name = "[provider] profile"
    if not config_file.is_file():
        report.add(FAIL, name, f"{config_file} not found: set up the OCI key")
        return
    parser = configparser.ConfigParser()
    parser.read(config_file)
    # configparser keeps [DEFAULT] apart from the other sections
    found = bool(parser.defaults()) if profile == "DEFAULT" else parser.has_section(profile)
    if found:
        report.add(PASS, name, f"{profile} in {config_file}")
    else:
        report.add(FAIL, name, f"{profile} not found in {config_file}")


def check_environment(
    report: Report, environment: dict[str, str | None], provider: tuple[str, str]
) -> None:
    """Check the DB connections, the API key and the OCI compartment read from .env.

    Args:
        report: The report.
        environment: The output of config.read_environment().
        provider: (name, auth), see config.provider_choice.
    """
    report.section(".env")
    _check_db_variables(report, environment, "T2S_DATA_DB_")
    if environment.get("T2S_STORE_DB_USER"):
        _check_db_variables(report, environment, "T2S_STORE_DB_")
    else:
        report.add(
            WARN,
            "T2S_STORE_DB_USER",
            "empty: the index goes to the data DB user, which should be read-only",
        )

    name, auth = provider
    if auth == "api_key":
        hint = f"add the {name} API key"
        _check_set(report, "T2S_API_KEY", environment.get("T2S_API_KEY"), hint, secret=True)
    else:
        report.add(PASS, "T2S_API_KEY", f"not used (auth = {auth})")
    if name == "oci" and auth != "api_key":
        compartment = environment.get("T2S_OCI_COMPARTMENT_ID")
        hint = "add the OCID of the compartment used for the calls"
        _check_set(report, "T2S_OCI_COMPARTMENT_ID", compartment, hint, secret=True)
    else:
        report.add(PASS, "T2S_OCI_COMPARTMENT_ID", "not used")


def check_settings(
    report: Report, data: dict | None, environment: dict[str, str | None]
) -> tuple[ModelSettings | None, Settings | None]:
    """Check that the model settings, and then all the settings, can be built.

    Args:
        report: The report.
        data: The parsed configuration, or None.
        environment: The output of config.read_environment().

    Returns:
        (model settings, all settings); each is None if it cannot be built.
    """
    report.section("Settings")
    if data is None:
        report.add(FAIL, "settings", "the configuration file is missing or invalid")
        return None, None

    models = None
    name = "model settings ([provider], [llm], [embeddings])"
    try:
        models = model_settings_from_dict(data, environment)
        endpoint = models.provider.base_url or "default OpenAI endpoint"
        report.add(PASS, name, f"loaded, endpoint {endpoint}")
    except (TypeError, ValueError) as e:
        report.add(FAIL, name, str(e))

    settings = None
    name = "all settings (config.toml + .env)"
    try:
        settings = settings_from_dict(data, environment)
        report.add(PASS, name, f"loaded, schema owner {settings.schema_owner}")
    except (TypeError, ValueError) as e:
        report.add(FAIL, name, str(e))
    return models, settings


def _check_db_variables(report: Report, environment: dict[str, str | None], prefix: str) -> None:
    """Check user, password, DSN and the optional wallet of one DB connection.

    Args:
        report: The report.
        environment: The output of config.read_environment().
        prefix: "T2S_DATA_DB_" or "T2S_STORE_DB_".
    """
    for suffix in ("USER", "PASSWORD", "DSN"):
        variable = prefix + suffix
        secret = suffix == "PASSWORD"
        _check_set(report, variable, environment.get(variable), "add it to .env", secret)

    wallet_dir = environment.get(prefix + "WALLET_DIR")
    if not wallet_dir:
        return
    name = f"{prefix}WALLET_DIR"
    if (Path(wallet_dir) / "tnsnames.ora").is_file():
        report.add(PASS, name, f"{wallet_dir} (tnsnames.ora found)")
    else:
        report.add(FAIL, name, f"{wallet_dir}: no tnsnames.ora, not a wallet directory")


def _check_set(report: Report, name: str, value: object, hint: str, secret: bool = False) -> None:
    """Check that a value is not empty.

    Args:
        report: The report.
        name: The setting checked.
        value: The value.
        hint: How to fix it when empty.
        secret: Never print the value, only "set".
    """
    text = _text(value)
    if not text:
        report.add(FAIL, name, f"missing: {hint}")
    elif secret:
        report.add(PASS, name, "set")
    else:
        report.add(PASS, name, text)


def _check_identifier(report: Report, name: str, value: str) -> None:
    """Check that a value is a simple Oracle identifier.

    Args:
        report: The report.
        name: What is checked.
        value: The value.
    """
    try:
        report.add(PASS, name, safe_identifier(value))
    except ValueError as e:
        report.add(FAIL, name, str(e))


# ------------------------------------------------------------------ databases
def check_databases(
    report: Report,
    settings: Settings,
    connect_to: Callable[[DBSettings], oracledb.Connection] = connect,
) -> int | None:
    """Connect to the data DB and to the store DB and check what each one needs.

    Args:
        report: The report.
        settings: The settings.
        connect_to: Opens a connection (replaced in the tests).

    Returns:
        The size of the embeddings already in the index, or None if unknown.
    """
    report.section("Database")
    connection = _connect(report, "data DB: connection", settings.data_db, connect_to)
    if connection is not None:
        try:
            _safely(report, "data DB: checks", check_data_db, connection, settings)
        finally:
            connection.close()

    name = "store DB: connection"
    if settings.store_db == settings.data_db:
        name += " (same user as the data DB)"
    connection = _connect(report, name, settings.store_db, connect_to)
    if connection is None:
        return None
    try:
        return _safely(report, "store DB: checks", check_store_db, connection, settings)
    finally:
        connection.close()


def check_data_db(report: Report, connection: oracledb.Connection, settings: Settings) -> None:
    """Check that the data user sees the schema and has read-only privileges.

    Args:
        report: The report.
        connection: A connection of the data DB user.
        settings: The settings.
    """
    owner = settings.schema_owner
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM all_objects"
            " WHERE owner = :owner AND object_type IN ('TABLE', 'VIEW', 'SYNONYM')",
            owner=owner,
        )
        (count,) = cursor.fetchone()
    name = f"data DB: tables of {owner}"
    if count:
        report.add(PASS, name, f"{count} tables, views and synonyms visible")
    else:
        report.add(FAIL, name, "none visible: check [index] schema_owner and the grants")
    check_read_only(report, connection, settings)


def check_read_only(report: Report, connection: oracledb.Connection, settings: Settings) -> None:
    """Warn if the data user can change data (best effort: direct grants only).

    Args:
        report: The report.
        connection: A connection of the data DB user.
        settings: The settings.
    """
    name = "data DB: read-only user"
    if settings.data_db.user.upper() == settings.schema_owner:
        report.add(WARN, name, "the user owns the data schema: use a separate read-only user")
        return

    with connection.cursor() as cursor:
        cursor.execute("SELECT privilege FROM session_privs")
        system = {row[0] for row in cursor.fetchall()} - READ_ONLY_PRIVILEGES
        placeholders = ", ".join(f":p{i}" for i in range(len(WRITE_OBJECT_PRIVILEGES)))
        cursor.execute(
            "SELECT DISTINCT privilege FROM user_tab_privs"
            f" WHERE grantee = USER AND privilege IN ({placeholders})",
            {f"p{i}": p for i, p in enumerate(WRITE_OBJECT_PRIVILEGES)},
        )
        objects = {f"{row[0]} on objects" for row in cursor.fetchall()}

    extra = sorted(system) + sorted(objects)
    if extra:
        report.add(WARN, name, f"it can also: {', '.join(extra)}")
    else:
        report.add(PASS, name, "no write privileges granted directly")


def check_store_db(
    report: Report, connection: oracledb.Connection, settings: Settings
) -> int | None:
    """Check the database version, the index tables and what phase 1 has stored.

    Args:
        report: The report.
        connection: A connection of the store DB user.
        settings: The settings.

    Returns:
        The size of the embeddings already in the index, or None if there are none.
    """
    major = int(connection.version.split(".")[0])
    name = "store DB: version (23ai or later, VECTOR type)"
    report.add(PASS if major >= 23 else FAIL, name, f"Oracle {connection.version}")

    index_table, examples_table = store_table_names(settings.table_prefix)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT table_name FROM user_tables WHERE table_name IN (:a, :b)",
            a=index_table,
            b=examples_table,
        )
        existing = {row[0] for row in cursor.fetchall()}
        cursor.execute("SELECT privilege FROM session_privs")
        privileges = {row[0] for row in cursor.fetchall()}
        cursor.execute("SELECT role FROM session_roles")
        roles = {row[0] for row in cursor.fetchall()}

    _check_store_tables(report, existing, [index_table, examples_table], privileges)
    if settings.retrieval.text_search:
        name = "store DB: CTXAPP role (text_search = true)"
        if "CTXAPP" in roles:
            report.add(PASS, name, "granted")
        else:
            report.add(
                FAIL, name, "missing: GRANT CTXAPP to the store user, or text_search = false"
            )

    dimension = None
    if index_table in existing:
        dimension = _check_index_content(report, connection, index_table, settings.schema_owner)
    if examples_table in existing:
        _check_examples(report, connection, examples_table, settings.schema_owner)
    return dimension


def _check_store_tables(
    report: Report, existing: set[str], needed: list[str], privileges: set[str]
) -> None:
    """Check that the index tables exist, or that the user can create them.

    Args:
        report: The report.
        existing: Index tables found in the store schema.
        needed: All the index tables.
        privileges: System privileges of the store user.
    """
    name = "store DB: index tables"
    missing = [table for table in needed if table not in existing]
    if not missing:
        report.add(PASS, name, f"{', '.join(needed)} found")
        return
    # the examples table has an IDENTITY column, which needs CREATE SEQUENCE
    lacking = [p for p in STORE_CREATE_PRIVILEGES if p not in privileges]
    if lacking:
        report.add(
            FAIL, name, f"missing {', '.join(missing)}; to create them GRANT {', '.join(lacking)}"
        )
    else:
        report.add(WARN, name, f"missing {', '.join(missing)}: run t2sql init-store")


def _check_index_content(
    report: Report, connection: oracledb.Connection, index_table: str, owner: str
) -> int | None:
    """Check that phase 1 indexed the schema, and read the size of the embeddings.

    Args:
        report: The report.
        connection: A connection of the store DB user.
        index_table: Name of the index table (a validated identifier).
        owner: Schema owner.

    Returns:
        The size of the stored embeddings, or None if the index is empty.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT COUNT(*), MAX(VECTOR_DIMENSION_COUNT(embedding)) FROM {index_table}"
            " WHERE schema_owner = :owner",
            owner=owner,
        )
        count, dimension = cursor.fetchone()
    name = f"store DB: index of {owner}"
    if count:
        report.add(PASS, name, f"{count} tables, embeddings of size {dimension}")
        return dimension
    report.add(WARN, name, "no table indexed yet: run t2sql index (phase 1)")
    return None


def _check_examples(
    report: Report, connection: oracledb.Connection, examples_table: str, owner: str
) -> None:
    """Report how many few-shot examples are loaded (they are optional).

    Args:
        report: The report.
        connection: A connection of the store DB user.
        examples_table: Name of the examples table (a validated identifier).
        owner: Schema owner.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT COUNT(*) FROM {examples_table} WHERE schema_owner = :owner", owner=owner
        )
        (count,) = cursor.fetchone()
    name = "store DB: few-shot examples"
    if count:
        report.add(PASS, name, f"{count} examples")
    else:
        report.add(WARN, name, "none (optional): t2sql load-examples")


def _connect(
    report: Report,
    name: str,
    db_settings: DBSettings,
    connect_to: Callable[[DBSettings], oracledb.Connection],
) -> oracledb.Connection | None:
    """Open a connection and report the outcome.

    Args:
        report: The report.
        name: What is checked.
        db_settings: The connection settings.
        connect_to: Opens a connection.

    Returns:
        The connection, or None if it failed.
    """
    try:
        connection = connect_to(db_settings)
    except Exception as e:  # any driver or network error is a failed check
        report.add(FAIL, name, _one_line(e))
        return None
    report.add(PASS, name, f"user {db_settings.user}, Oracle {connection.version}")
    return connection


# ------------------------------------------------------------------ models
def check_models(
    report: Report,
    settings: ModelSettings,
    index_dimension: int | None,
    llm: LLMClient | None = None,
    embedder: Embedder | None = None,
) -> None:
    """Send one short request to the LLM and one to the embedding model.

    Args:
        report: The report.
        settings: The model settings.
        index_dimension: Size of the embeddings already in the index, or None.
        llm: The LLM client (default: built from the settings).
        embedder: The embedding client (default: built from the settings).
    """
    report.section("Models")
    if llm is None or embedder is None:
        provider = settings.provider
        try:
            client = create_openai_client(provider)
            llm = llm or make_llm(settings.llm, client)
            # a Cohere model creates its own OCI SDK client here
            embedder = embedder or make_embedder(settings.embeddings, provider, client)
        except Exception as e:  # e.g. an OCI key that cannot be read
            report.add(FAIL, f"{provider.name} client (auth = {provider.auth})", _one_line(e))
            return

    name = f"LLM {settings.llm.model} (Responses API)"
    _safely(report, name, _check_llm, llm, name)

    api = "Embeddings API"
    if embedding_api(settings.provider, settings.embeddings.model) == "cohere":
        api = "OCI SDK embed_text"
    name = f"embedding model {settings.embeddings.model} ({api})"
    dimension = _safely(report, name, _check_embedder, embedder, name)

    if dimension is not None and index_dimension is not None:
        name = "embedding size vs index"
        if dimension == index_dimension:
            report.add(PASS, name, f"both {dimension}")
        else:
            report.add(
                FAIL,
                name,
                f"index {index_dimension}, model {dimension}: "
                "run t2sql index --force and reload the examples",
            )


def _check_llm(report: Report, llm: LLMClient, name: str) -> None:
    """Check that the LLM returns a non-empty answer.

    Args:
        report: The report.
        llm: The LLM client.
        name: What is checked.
    """
    answer = llm.complete([{"role": "user", "content": PREFLIGHT_PROMPT}])
    if answer.strip():
        report.add(PASS, name, f"answers: {_one_line(answer)[:40]}")
    else:
        report.add(FAIL, name, "empty answer")


def _check_embedder(report: Report, embedder: Embedder, name: str) -> int | None:
    """Check that the embedding model returns a vector.

    Args:
        report: The report.
        embedder: The embedding client.
        name: What is checked.

    Returns:
        The size of the vector, or None if no vector was returned.
    """
    vectors = embedder.embed(["preflight check"])
    if not vectors or not vectors[0]:
        report.add(FAIL, name, "empty answer")
        return None
    report.add(PASS, name, f"answers, vectors of size {len(vectors[0])}")
    return len(vectors[0])


# ------------------------------------------------------------------ helpers
def _safely(report: Report, name: str, check: Callable, *args):
    """Run a check, turning an unexpected error into a failed line.

    Args:
        report: The report.
        name: What is checked (used only if the check raises).
        check: The check function; it receives the report and *args.
        *args: Further arguments of the check.

    Returns:
        What the check returns, or None if it raised.
    """
    try:
        return check(report, *args)
    except Exception as e:  # the preflight reports every problem instead of stopping
        report.add(FAIL, name, _one_line(e))
        return None


def _one_line(error: object) -> str:
    """Turn an error (or any text) into a single short line.

    Args:
        error: An exception or a string.

    Returns:
        The first line, at most 200 characters.
    """
    lines = str(error).strip().splitlines() or [type(error).__name__]
    return lines[0][:200]


def _section(data: dict | None, name: str) -> dict:
    """Return a section of config.toml, empty if it is missing or not a table.

    Args:
        data: The parsed configuration, or None.
        name: The section name.

    Returns:
        The section.
    """
    section = (data or {}).get(name, {})
    return section if isinstance(section, dict) else {}


def _text(value: object) -> str | None:
    """Normalize a configuration value: empty strings become None.

    Args:
        value: A value from config.toml or the environment.

    Returns:
        The stripped string, or None.
    """
    if value is None:
        return None
    text = str(value).strip()
    return text or None
