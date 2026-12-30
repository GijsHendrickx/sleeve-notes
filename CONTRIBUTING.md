# Contributing

How to set up and run the app is in the [README](README.md), the conventions of the code are in [CLAUDE.md](CLAUDE.md), and what to do when something breaks is in the [runbook](RUNBOOK.md).

## A change

1. **Say what it is for first.** A few lines in the pull request: what can someone do afterwards, how do we see that it works, and what is not part of it.
2. **Work on a branch.** `main` goes to staging by itself once the checks pass.
3. **Add a test** for what changes. A route that takes an id also goes in `webapp/core/tests_tenant_isolation.py`.
4. **Run the checks:**

   ```
   uvx ruff check .
   cd webapp && python manage.py test
   ```

CI runs the same, plus a search for keys through the whole history and a check for libraries with a known leak.

## Libraries

Every version is fixed in `uv.lock`, and CI and the Docker image install exactly those. After a change in `pyproject.toml`, run `uv lock` and commit the result. Dependabot opens the updates.

## The database

Going back to the previous version of the app does not take the database back. So a migration must also work with the version before it: add a column first, and remove the old one in a later release, when nothing uses it any more.

A new table with something about a user gets a foreign key to the user with `on_delete=CASCADE`, so that deleting an account takes it along. Data without such a key is removed in `webapp/users/services.py`.

## Keys

Keys belong in your local environment file or in the settings of the host, never in the code. This repository is public. If a key was committed, replace it at the service first: removing it from the code is not enough.
