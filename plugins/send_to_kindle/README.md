# Send to Kindle from Content Server

Current version: **1.1.0**. See [CHANGELOG.md](CHANGELOG.md) for release notes.

This optional multi-file content-server plugin adds a **Send to Kindle** button
to the actions on content-server book details pages. The button is not shown
unless the plugin is installed and enabled.

## Install

The plugin requires calibre 9.12.0 or later. To install a downloaded plugin
ZIP, run:

```sh
calibre-customize -a Send_to_Kindle.zip
```

To build and install the plugin from its source directory, run:

```sh
calibre-customize -b .
```

Restart the content server after installing or updating the plugin. Open a
book's details page in the content server to find the **Send to Kindle** button
in its actions. The recipient picker, delivery form, and status display open in
a dialog from that button.

## Configure

1. Configure a From address and, normally, an SMTP relay in **Preferences →
   Sharing → Email**. The plugin uses these existing calibre settings.
2. Add that From address to Amazon's [Approved Personal Document Email
   List](https://www.amazon.com/mycd) so Amazon accepts mail from it.
3. Access the content server through a signed-in account. Sending and job
   status are unavailable to anonymous users, even when anonymous browsing is
   enabled.

Kindle delivery addresses configured in calibre's email preferences appear with
their aliases; a manually entered address is saved there without an alias for
later use. Books are always sent as EPUB. If a book has no EPUB, calibre
converts a supported source format before sending and reports the conversion
status in the dialog. Attachments are limited to 50 MiB and sent to an Amazon
`@kindle.com`, `@kindle.cn`, `@free.kindle.com`, or `@free.kindle.cn` address.

The plugin keeps the attachment temporarily on the server while email is sent.
Job status is private to the authenticated user who initiated the send and is
discarded ten minutes after delivery completes.
