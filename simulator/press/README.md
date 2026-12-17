# Millbrook Press

This is a standalone GitHub Pages mirror of the [public reading room](https://atlas.mikegulik.com/sites/).
Only editions approved by the Atlas owner enter the public catalog. No private
account credentials, inference calls or world data files are needed.

1. Put the contents of this folder (including `.github`) at the root of a new
   public repository with `main` as its default branch. Do **not** upload the
   simulator repository or a world save.
2. In Settings → Pages, choose **GitHub Actions**. Optionally require reviewers
   on the `github-pages` environment to add a second deployment gate.
3. Start **Millbrook Press** under Actions. It tests, downloads and validates
   the approved catalog and renders static HTML. Pull requests build only.
   Main updates, hourly refreshes and manual runs publish to Pages.

Review new sites on the [private computer desk](https://world.mikegulik.com/?dashboard=computer).
Unpublishing removes an edition from Atlas immediately; a mirror updates on its
next successful build. Anyone can copy a published edition.

Local verification (Python 3.11+, in a fresh directory): `python3 -m unittest -v`
then `python3 publish.py`. Serve `_site/` with any static file server.
