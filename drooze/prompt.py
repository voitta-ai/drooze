"""Prompts live as Markdown files in <package>/prompts/, next to the code that sends them."""

import os


def load(package_file, name):
    """The text of <package>/prompts/<name>.md, as it is in the file."""
    path = os.path.join(os.path.dirname(os.path.abspath(package_file)), "prompts", name + ".md")
    with open(path, encoding="utf-8") as f:
        return f.read()


def sections(package_file, name):
    """A file of '## key' sections, as {key: text}; anything before the first section is a comment."""
    out, key = {}, None
    for line in load(package_file, name).splitlines():
        if line.startswith("## "):
            key = line[3:].strip()
            out[key] = []
        elif key:
            out[key].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}
