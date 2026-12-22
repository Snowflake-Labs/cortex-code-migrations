---
name: confirm-project-dir
description: Confirm the project directory and name with the user before initialization
license: Proprietary. See License-Skills for complete terms
---

# Confirm Project Directory

Ask the user:

> "Set up the migration project in `<project_dir>`?"
>
> 1. **Yes, use it** — Proceed with the current directory.
> 2. **Use a different location** — I'll ask for a path.

**If option 1:** ask in the same turn what to name the project, offering the
directory's name as the default:

> "What should the project be called? (default: `<directory name>`)"

Then call, with the name the user gave (or the user's brief already named):

```
configure(project_dir_confirmed=true, project_name=<name>)
```

Omit `project_name` when the user keeps the default; scai then names the
project after its directory. The name is applied when the project is created,
so it has no effect on a directory that already holds a project.

**If option 2:** Ask the user: "What path should I use for the migration project?" Then call:

```
configure(project_dir=<path>)
```

The machine will re-check and re-confirm the new path.
