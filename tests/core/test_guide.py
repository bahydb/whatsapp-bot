"""The guide in docs/: every page is in the menu, every link and picture leads somewhere, every command exists."""
import re
from pathlib import Path

from app.bot_texts.commands import BUILTIN_COMMANDS_REGISTRY

DOCS = Path(__file__).resolve().parents[2] / "docs"
PAGES = {page.stem: page.read_text(encoding="utf-8") for page in DOCS.glob("*.md")}


def anchors(text: str) -> set[str]:
    """The names GitHub gives to the headings. With "input: GFM" in _config.yml, numbers at the start stay."""
    heads = re.findall(r"^#{2,3} (.+)$", text, re.M)
    return {re.sub(r"[^\w\- ]", "", head.lower()).strip().replace(" ", "-") for head in heads}


def test_every_page_is_in_the_menu():
    groups = re.findall(r"pages: \[(.+)\]", (DOCS / "_data/menu.yml").read_text(encoding="utf-8"))
    menu = [name.strip() for group in groups for name in group.split(",")]
    assert sorted(menu) == sorted(PAGES)


def test_links_between_pages_work():
    wrong = []
    for name, text in PAGES.items():
        for page, anchor in re.findall(r'(?:\]\(|href=")([\w-]+)\.(?:md|html)(?:#([\w-]+))?[)"]', text):
            if page not in PAGES or (anchor and anchor not in anchors(PAGES[page])):
                wrong.append(f"{name}: {page}#{anchor}")
    assert not wrong


def test_readme_links_to_pages_that_exist():
    readme = (DOCS.parent / "README.md").read_text(encoding="utf-8")
    pages = re.findall(r"github\.io/whatsapp-bot/([\w-]+)\.html", readme)
    assert pages and set(pages) <= set(PAGES)
    assert all((DOCS.parent / file).is_file() for file in re.findall(r'(?:src|srcset)="([^"]+)"', readme))


def test_every_picture_is_there_in_light_and_dark():
    for name, text in PAGES.items():
        for picture in re.findall(r'picture\.html name="([\w-]+)"', text):
            for colours in ("light", "dark"):
                assert (DOCS / f"pictures/{picture}-{colours}.png").is_file(), f"{name}: {picture}-{colours}"


def test_picture_sizes_are_right():
    """With a wrong size the text jumps while the picture is loading."""
    from PIL import Image
    for name, text in PAGES.items():
        for picture, width, height in re.findall(r'picture\.html name="([\w-]+)"(?: bare=true)? size="(\d+)x(\d+)"', text):
            with Image.open(DOCS / f"pictures/{picture}-light.png") as image:
                assert image.size == (int(width), int(height)), f"{name}: {picture}"


def test_every_command_is_in_the_guide():
    written = set(re.findall(r"`(-[^`<@]+?)(?: [<@][^`]*)?`", PAGES["commands"]))
    for command in BUILTIN_COMMANDS_REGISTRY.values():
        if "friday" not in command.key:  # only the owner's own bot has it
            assert [word for word in command.default_triggers if word not in written] == [], command.key
