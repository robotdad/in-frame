# Running an optional scan queue

The app host watches Jellyfin and owns the queue, even when no browser is open. A producer can run on that host or use the pull client on a trusted compute machine. The deployment supplies media access, idle checks, model installation, matching policy and a trusted result importer. The repository includes a reference offline scanner, the scheduler, a client and the [result formats](DATA.md). It does not provision remote machines.

## First installation

1. Build the [catalog](README.md#run-on-your-computer) and start one app process. Set `INFRAME_DECISIONS` to a durable, private writable directory on local storage separate from imported data. The queue uses `scheduler-v1.sqlite` there. Host review decisions remain in their own file.
2. Generate a dedicated random token with `secrets.token_hex(32)` and store it privately on trusted workers. Set `scheduler.workerSha256` in the trusted [review feed](DATA.md#cast-review-feed) to `hashlib.sha256(token.encode("ascii")).hexdigest()`. Keep the raw token out of the feed. Start with `titles: []` only for an empty installation. Preserve the scheduler object on every atomic feed refresh. Only trusted operators may write this file. Remove the object to disable scheduling. The next refresh picks up key rotations.
3. Optionally include `scheduler.priority`, an ordered list of recently played or in-progress item IDs to seed the first catalog without storing viewer names or watch histories. The scheduler checks sessions about every 12 seconds and the newest 150 movies and episodes every three minutes. Refresh the catalog after bulk imports exceeding that window. Newly indexed titles join the queue as well.
4. Allow a trusted worker to POST to `/worker` through the existing private HTTPS origin. Preserve host checks, strip spoofed identity headers and keep the worker header out of logs. The route also requires the normal app access boundary. The sample client supports a private LAN proxy granting access to that host. For individual login deployments configure a trusted machine identity at the proxy before using this client. Never enable anonymous household access solely to admit a worker.

## Pulling work

Use [worker.py](worker.py) with an operator-supplied adapter. The following example shows a single admission cycle. The adapter resolves Jellyfin IDs against an authorized catalog and provides the media and model integrations.

```python
from worker import Worker

def run_one(origin, token, adapter):
    client = Worker(origin, token)
    for job in client.pending()["jobs"]:
        cut = adapter.resolve_if_idle(job["item"], job["source"])
        if not cut:
            continue
        lease = client.claim(job["item"], cut.source_id)
        if not lease:
            continue
        submitted = False
        try:
            result = adapter.scan_and_validate(cut, cancel=lease.stop)
            if result and lease.renew():
                adapter.submit_atomically(cut, result)
                submitted = True
        finally:
            lease.close(submitted)
        return
```

- Active playback wins, with the longest waiting active title first. Duplicates share one job. Arrivals precede recent viewing and the backlog. Pause drops live priority. Work already admitted may finish. Each request returns at most 512 candidates. Use `pending(offset=512)` and subsequent pages if none qualify. Refresh the head between jobs.
- A blank source allows a worker to resolve a unique cut. Never guess among editions. Match the supplied source exactly when present. One timeline per item is supported. Preserve existing group references when another edition appears. Set aside conflicting cuts for operator review.
- The client sends JSON and a dedicated `X-InFrame-Worker` header. A claim is exclusive for 120 seconds and renews every 35 seconds. Release failed claims and back off locally. Submission grants ten minutes for import, then an absent result can be retried. Avoid overwriting existing results. A real matching timeline makes playback Ready even during a scene with no detections. Processing means a current lease or a submitted result awaiting import. Waiting covers unclaimed and unsupported cuts.
- `pending()["people"]` returns outstanding actor IDs when profiles lack combined credits. Resolve identities independently against trusted metadata, e.g. with `enrich.details` on a private Seerr-enabled importer. Supply `scheduler.profiles` keyed by person ID, with the matching `name` and `credits` from that function. Cache successful empty results too. Keep access keys, source paths, scene photos and face vectors out of these requests. A browser's Seerr preference controls outbound links independently.
- Publish referenced assets before the feed. Preserve approvals on the server. Back up before migration and check importer receipts. Stop new claims before rolling back. An older app ignores this optional feed extension.

## Hardware notes from a mixed fleet

A Windows RTX 4080 desktop and two ARM64 DGX Spark workers used one guarded scan per device. A local mirror avoided competing with playback on the media server. On one Spark a bounded next-file upload overlapped inference. The other accepted only small mirror-backed episodes. Keep aggregate server reads capped and test a competing foreground workload before leaving workers unattended.

On this workload cutting the post-success gap from 45 to 10 seconds helped short episodes. A nominal 25 MiB/s mirror cap yielded about 12–13 MiB/s in a short trial. Measure transfer, decode, inference, matching and publication separately before raising concurrency. Extra memory alone does not speed up staging. Check the actual ONNX provider and FFmpeg decoder. Parse structured codec metadata because side data can corrupt a CSV codec label and silently select software decoding. Preserve display aspect ratio and align subsampled chroma crop origins to even pixels. Check a wide, high-bit-depth example visually before backfilling an entire library.
