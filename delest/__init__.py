"""Délest: replace a movie or a full season by a lighter release with the same content.

Radarr and Sonarr never replace a file to save space. Délest checks one
title at a time (the heaviest per minute first), searches through the
*arr, keeps only a release with the same content (French audio in a MULTi
profile, 2160p, HDR, the same cut, never shorter) at most ``DELEST_RATIO``
of the current size, grabs it, and imports it over the old file
(ManualImport, which the *arr would refuse as "not an upgrade").

The finished download is imported either when its downloader hands it over
(``POST /hook/import`` on ``DELEST_HOOK_PORT``, used by flood-sync), or by
watching the *arr queue for it (``DELEST_QUEUE_IMPORT``): the *arr blocks
it, Délest imports it by its download id.

A web page (``DELEST_PORT``, LAN only, no login) shows what was checked and
why nothing was taken, release by release, and sets the pace and the titles
excluded by hand.

Run ``python -m delest --selftest`` for a dependency-free sanity check.
"""
