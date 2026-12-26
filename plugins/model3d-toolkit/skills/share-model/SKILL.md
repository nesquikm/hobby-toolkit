---
name: share-model
description: >-
  Gets a finished browser 3D model to other people: scans it for private text, packs it into one self-contained HTML file that opens offline with a double-click, or publishes the viewer as a web page or
  claude.ai artifact, and checks the result. Use it for "pack it into one file", "make a single HTML I can send", "send the 3D model to a friend", "publish the 3D model", "put the model online",
  "update the published model", "is there anything private in it", "it must work without internet". Only for models made with this plugin. Not for other web pages, for exporting to
  STL or 3D printing, or for building or correcting the model.
argument-hint: "[model folder] [file or page]"
---

# Share a model

Sending a file or publishing a page cannot be taken back. **Publish only when the user asked for it**, and say who will be able to see it. Packing a local file is always fine.

## Commands

Shell variables do not survive between Bash calls, so start every call with these two lines.

```bash
export M3D_DATA="${CLAUDE_PLUGIN_DATA}"
S="${CLAUDE_PLUGIN_ROOT}/scripts"
```

If the session's permission rules refuse a command with variables, write one plain command per call with the full script path and leave `M3D_DATA` out:
the packages are then kept in `~/.cache/model3d-toolkit`, so `setup.mjs` must have run that way too.

```bash
node "$S/assemble.mjs" "<model>"                          # 1. fresh viewer/data
node "$S/page.mjs" "<model>"                              # 2. the page works
python3 -I "$S/scan.py" "<model>/viewer" "<model>/specs"  # 3. private text
node "$S/pack.mjs" "<model>" --out "<file>.html"          # 4. one offline file
python3 -I "$S/scan.py" "<file>.html"                     # 5. scan what will really be sent
node "$S/page.mjs" --file "<file>.html"                   # 6. the packed file works with the network off
```

`page.mjs` on a model folder needs internet, because the page loads three.js from its CDN. Packing does not: it uses the copy that `setup.mjs` installed. If a script says that packages or a browser are missing, run `node "$S/setup.mjs"` once.

If the model was changed since its last full check, use the skill `model3d-toolkit:check-model` first.

## The private-text scan

Everything in `viewer/` can be read by anybody who gets it, also what the page does not show: notes in the specs, sources, file names, comments in the code.
`scan.py` looks for emails, phone numbers, keys, home folders, order, tracking and serial numbers, prices, coordinates, and private data in pictures; `--help` says which forms it does not know. Names it cannot know: put them into a text file, one per line,
and add `--words words.txt`, for the folder and for the packed file. They are also found inside file names and longer words. Keep that file out of the model, and ask the user which ones if you do not know.

- **Remove every hit before sharing,** also one that "was always there". Remove it in `specs/`, `assembly.mjs` or the code and run `assemble.mjs` again; an edit in `viewer/data/` comes back.
- Edit by hand. A broad search-and-replace once broke the viewer's code. Afterwards run the page again.
- **`NOT READ` is a finding:** a file, or a file embedded in the page, that is neither text nor a known picture. Say what it is, or take it out.
- **A clean scan is no proof.** An order number in an unusual form can pass a scan with 0 hits. So also read all notes, labels and open questions once with the eyes of a stranger:
  who bought it, where, when, for how much, whose is it, where does it stand?
- Look at the pictures that are part of the model: serial numbers, addresses and faces in a label or a photo texture.
- Printed logos and maker's CAD belong to their makers. Tell the user when the model contains them, before it goes public.

## A: one file

`pack.mjs` puts the code, three.js, the data and the meshes into one HTML file. It opens with a double-click on a computer; some mail programs and phones refuse to run HTML attachments, so suggest a file share or a page.
It stops if `viewer/data` is older than the specs, and warns about code that cannot work from one file.
The packed file is generated: never edit it, pack again. Tell the user its path and size.

## B: a page

Publish the **contents of `viewer/`**, with the same relative paths and `index.html` at the top. Never publish `sources/`, `specs/`, scratch files or the packed file beside it.

**claude.ai artifact,** if the session has tools for artifacts:

1. Read the tool's own guide first, if it has one, and follow it where it differs from this list.
2. New page: no old identifier, a title, a short icon word. It starts private; only the user changes who can see it.
3. Update: read the live version and its files first. If somebody changed it since your last version, compare before you replace. Send what changed, and remove files that no longer exist.
4. Compare the served file list with the local one.

The viewer is made for the strict rules of such hosts: three.js only from the CDN in the import map, no `.glb` (meshes are `.gltf.json`), no `eval`, no `fetch` of `data:` addresses, no need for localStorage.
Keep it that way when you add something; `page.mjs` tests under the same kind of rules.

**Any static web host** (the user's own site, GitHub Pages): upload the contents of `viewer/`. No server code is needed. Use the user's own tool and account, and ask before you create anything.

**No such tool in the session:** hand over the packed file and say how to publish the folder.

## Afterwards

Open the live page if you have a browser tool: parts load, it turns, it comes apart, the console is clean. If you could not, say "not looked at live".
Write into the model's README: date, where it is, which version. Give the user the link or path and who can see it now.
