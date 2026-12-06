"""Mac file types and their Linux MIME types.

The Mac knows a document by its type and creator, kept by the file system;
Linux knows it by its name and its first bytes. This table joins the two
for the kinds mac68k knows, so that

- a Linux file gets a type and creator on the Mac (hfsfolder.py) even
  without a "name.idump" beside it;
- a Mac program's shortcut says which MIME types it opens (shortcut.py),
  and GNOME (Nautilus, "Open With") offers it for those files, with the
  document icon the program has for that type.

Kinds whose files carry no mark of their own (a MacWrite document, a
plain PICT) are left out: GNOME could not tell them from other files.
"""

import os
from collections import namedtuple

Kind = namedtuple("Kind", "type creator mime comment magic globs")

KINDS = [
    Kind(b"STAK", b"WILD", "application/x-hypercard-stack", "Pilha do HyperCard",
         (4, b"STAK"), ()),
    Kind(b"TEXT", b"ttxt", "text/plain", "Texto", None, ("*.txt", "*.text")),
]

BY_TYPE = {k.type: k for k in KINDS}


def guess(name, data):
    """The kind of a Linux file without a .idump, by its first bytes or
    its name; None if unknown."""
    for k in KINDS:
        if k.magic:
            ofs, mark = k.magic
            if data[ofs:ofs + len(mark)] == mark:
                return k
    ext = os.path.splitext(name)[1].lower()
    for k in KINDS:
        if any(g[1:] == ext for g in k.globs):
            return k
    return None


def mime_types(types):
    """The MIME types for the Mac types a program opens (its FREFs), in
    the table's order."""
    return [k.mime for k in KINDS if k.type in types]


def own_mime_types():
    """The kinds GNOME does not know already: mac68k describes them in a
    shared-mime-info package (text/plain is GNOME's own)."""
    return [k for k in KINDS if k.mime.startswith("application/x-")]


def mime_package():
    """The shared-mime-info XML for own_mime_types()."""
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">']
    for k in own_mime_types():
        out.append('  <mime-type type="%s">' % k.mime)
        out.append("    <comment>%s</comment>" % k.comment)
        if k.magic:
            ofs, mark = k.magic
            out.append('    <magic priority="60"><match type="string" offset="%d" value="%s"/></magic>'
                       % (ofs, mark.decode("latin-1")))
        for g in k.globs:
            out.append('    <glob pattern="%s"/>' % g)
        out.append("  </mime-type>")
    out.append("</mime-info>")
    return "\n".join(out) + "\n"
