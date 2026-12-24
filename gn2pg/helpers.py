#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Main cli functions"""

import importlib.resources
import logging
import os
import re
import shutil
import subprocess
import sys
from os import listdir
from os.path import isfile, join
from pathlib import Path
from typing import Optional

from requests.exceptions import InvalidSchema

from gn2pg import _
from gn2pg.check_conf import is_valid_timezone
from gn2pg.download import Data
from gn2pg.env import CONFDIR

# from gn2pg.logger import logger
from gn2pg.store_postgresql import StorePostgresql
from gn2pg.utils import BColors

sh_col = BColors()

logger = logging.getLogger(__name__)

# Matches the commented example line of the template: # timezone = "..."
_TIMEZONE_LINE = re.compile(r"^#\s*timezone\s*=.*$", re.MULTILINE)


def ask_timezone() -> Optional[str]:
    """Ask the source timezone. Return None to keep the default (local time)."""
    while True:
        answer = input(
            _(
                "Source database timezone (IANA name, e.g. Europe/Paris; "
                "empty = local time of this machine) : "
            )
        ).strip()
        if not answer:
            return None
        if is_valid_timezone(answer):
            return answer
        print(_("Unknown timezone '%s', please try again.") % answer)


def set_timezone(toml_path: str, timezone: str) -> bool:
    """Uncomment and set the timezone parameter in a generated config file.

    Returns:
        bool: True if the line was found and replaced.
    """
    path = Path(toml_path)
    content = path.read_text(encoding="utf-8")
    new_content, count = _TIMEZONE_LINE.subn(f'timezone = "{timezone}"', content, count=1)
    if count == 0:
        logger.warning(_("Timezone line not found in %s, add it manually"), toml_path)
        return False
    path.write_text(new_content, encoding="utf-8")
    return True


def init(file: str, timezone: Optional[str] = None) -> None:
    """Init config file from template

    Args:
        file (str): The name of the configuration file to create.
        timezone (str, optional): Source timezone. If None and the session is
            interactive, the user is asked.
    """
    if timezone is not None and not is_valid_timezone(timezone):
        logger.critical(_("Unknown timezone '%s'"), timezone)
        sys.exit(1)

    # Get the path to the template file
    toml_src = importlib.resources.files(  # pylint: disable=too-many-function-args
        __package__ or "gn2pg"
    ).joinpath(  # pylint: disable=too-many-function-args
        "data", "gn2pgconfig.toml"
    )

    toml_dst = str(CONFDIR / file)

    # Check if the destination file already exists
    if Path(toml_dst).is_file():
        CONFDIR.mkdir(exist_ok=True)
        logger.info(_("Conf directory %s created"), str(CONFDIR))
        logger.warning(_("%s file already exists"), toml_dst)

        overwrite = input(
            _(
                f"{sh_col.color('header')}Would you like to overwrite file "
                f"{toml_dst}{sh_col.color('endc')} "
                f"([{sh_col.color('bold')}y{sh_col.color('endc')}]es"
                f"/[{sh_col.color('bold')}n{sh_col.color('endc')}]o) ? "
            )
        )

        if overwrite.lower() == "n":
            logger.warning(_("File %s will be preserved"), toml_dst)
            sys.exit(0)
        else:
            logger.warning(_("file %s will be overwritten"), toml_dst)

    logger.info(
        _("Creating TOML configuration file %(destination)s, from %(source)s"),
        {"destination": toml_dst, "source": toml_src},
    )
    shutil.copyfile(toml_src, toml_dst)

    # Timezone: option given on the command line, else ask when interactive
    if timezone is None and sys.stdin.isatty():
        timezone = ask_timezone()
    if timezone:
        set_timezone(toml_dst, timezone)

    edit_config(toml_dst)
    sys.exit(0)


def full_download_1source(ctrl, cfg):
    """Downloads from a single controler."""

    logger.debug(cfg)
    with StorePostgresql(cfg) as store_pg:
        try:

            downloader = ctrl(cfg, store_pg)
            logger.debug(
                _("%(source)s => Starting download using controler %(controler)s"),
                {"source": cfg.source, "controler": downloader.name},
            )
            downloader.store()
            logger.info(
                _("%(source)s => Ending download using controler %(controler)s"),
                {"source": cfg.source, "controler": downloader.name},
            )
            downloader.exit()
        except (AttributeError, InvalidSchema) as e:
            logger.critical(
                _("An error occured when trying to download data from %(source)s: %(error)s"),
                {"source": cfg.name, "error": e},
            )
            return


def full_download(cfg_ctrl):
    """Performs a full download of all sites and controlers,
    based on configuration file."""

    logger.info(cfg_ctrl)
    cfg_source_list = cfg_ctrl.source_list
    logger.info(_("Defining full download jobs"))
    for source, cfg in cfg_source_list.items():
        if cfg.enable:
            logger.info(_("Starting full download for source %s"), source)
            full_download_1source(Data, cfg)
        else:
            logger.info(_("Source %s is disabled"), source)


def update_1source(ctrl, cfg, since: Optional[str] = None):
    """[summary]

    Args:
        ctrl ([type]): [description]
        cfg ([type]): [description]
    """
    logger.debug(_("config source name %s"), cfg.name)
    logger.debug(_("controler %s"), ctrl)
    with StorePostgresql(cfg) as store_pg:
        try:
            downloader = ctrl(cfg, store_pg)
            logger.debug(
                _("%(source)s => Starting update (%(controler)s)"),
                {"source": cfg.source, "controler": downloader.name},
            )
            downloader.update(since=since)
            logger.info(
                _("%(source)s => Ending update (%(controler)s)"),
                {"source": cfg.name, "controler": downloader.name},
            )
            downloader.exit()
        except AttributeError as e:
            logger.critical(
                _("An error occured when trying to download data from %(source)s: %(error)s"),
                {"source": cfg.name, "error": e},
            )
            return


def update(cfg_ctrl, since: Optional[str] = None):
    """[summary]

    Args:
        cfg_ctrl ([type]): [description]
    """
    logger.info(cfg_ctrl)
    cfg_source_list = cfg_ctrl.source_list
    logger.info(_("Defining full download jobs"))
    for source, cfg in cfg_source_list.items():
        if cfg.enable:
            logger.info(_("Starting update for source %s"), source)
            update_1source(Data, cfg, since=since)
            logger.info(_("Ending update for source %s"), source)

        else:
            logger.info(_("Source %s is disabled"), source)


def edit_config(file_path: str) -> None:
    "Open config file in a text editor"
    editor = os.environ.get("EDITOR") or os.environ.get("VISUAL") or "nano"
    subprocess.run([editor, file_path], check=False)


def manage_configs(action: str, file: Optional[str] = None):
    """Manage config files from  config directory (list, read, edit)"""
    config_files = [
        f for f in listdir(CONFDIR) if isfile(join(CONFDIR, f)) and f.endswith(".toml")
    ]
    if action == "list":
        for i, config in enumerate(config_files):
            print(config)
    print("<manage_configs> action", action)
    if action in ("read", "edit"):
        print("<file>", file)
        if file == "empty":
            for i, config in enumerate(config_files):
                print(f"{i}: {config}")
            while True:
                try:
                    config_idx = int(input(_("choose config to open : ")))
                    file = config_files[int(config_idx)]
                except ValueError:
                    print(_("Sorry, you must enter a number."))
                except IndexError:
                    print(_(f"You must enter a number between 0 and {len(config_files)-1}"))
                break
        file_path = CONFDIR / file
        if action == "read":
            with open(file_path, "r", encoding="utf-8") as config_file:
                print(config_file.read())
        else:
            edit_config(file_path)
