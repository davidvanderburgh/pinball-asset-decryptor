# From Python's state to the page (PAD-2283)

How a change in Python reaches the screen, and what keeps the page answering while a big job runs. Shared code: every
maker's tabs use it.

1. `webui/state.py` `Store` holds one dict per tab and sends what changed through the `EventBus`.
2. `static/js/core/store.js` keeps the page's copy and redraws the components that read a changed key.

## Rules

- **The buffer is capped by bytes.** The bus keeps events so a page that lost its connection can catch up. It keeps 8 MB
  of events the page has had, and up to 64 MB of ones it has not. A page that asks for something older loads everything
  again.
- **Send rows in batches.** In a loop, use `with self.row_batch("rows"):` or `self.patch_items("rows", [(i, row), ...])`:
  one event for all the rows. A long list set again with few rows changed goes out as those rows.
- **Rows land together on the page**, at most once a frame. After a slow redraw the next rows wait three times as long as
  it took (half a second at most), so a slow computer has time for a click. Any other change keeps its place in the order.
- **`useNs(ns)` notes which keys a component reads** and redraws it only for those. Nothing to list by hand.
- **A component that shows something busy calls `useNs` itself.** What a child reads off an object its parent handed it
  counts as the parent's: the footer read the Shell's object, and every progress message redrew the whole page.

## Numbers

`python scripts/perf_pad2283.py <scratch> 3 before=<dir> after=<dir>`: Replace Audio with 6,000 sounds, a row clicked every
150 ms while the lengths are read and a job writes the footer 40 times a second. Medians of three runs in turn, with the
range where the runs differ much.

| | Before | After |
|---|---|---|
| Buffer after 100 refreshes of the list | 101.9 MB | 8.0 MB |
| Events sent during the scan | 3,806 | 803 |
| Click to painted row, median | 12 ms | 11 ms |
| Click to painted row, 95th percentile | 56 ms | 15 ms |
| Page busy | 59% | 17% |
| Slow page (a sixth of the speed): how far behind the job at the end | 22 s (20 to 26) | under 0.1 s |
| Slow page: click, median | 62 ms, or 28 s in one run of three | 94 ms (45 to 112) |
| Slow page: slowest click | 28 s | 0.33 s |

On the slow page the old median click looks quicker because the page was drawing rows from many seconds ago.
