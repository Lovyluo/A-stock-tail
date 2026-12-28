"""TEST_ONLY adapter for a dedicated offline process. Never imported by the dashboard."""
import base64
import json
from pathlib import Path

from overnight_quant.data import theme_changes, theme_update as update, ths_single_sample as ths
from overnight_quant.data.theme_publication import Request, encode, require
from overnight_quant.data.ths_history_clues import _read, explain_sample


def fixture(path, day, rows=None):
    if rows is None:
        rows = [dict(date=day, market=99, code="999991", name="演练甲", reason="演练新线索+演练同组"),
                dict(date=day, market=99, code="999992", name="演练乙", reason="演练同组")]
    path.write_bytes(encode(dict(status=200, content_type="application/json; charset=utf-8",
                                 body_b64=base64.b64encode(encode(dict(errocode=0, data=rows))).decode())))


class Demo(update.Update):
    synthetic = True

    def __init__(self, store, source, day, head):
        super().__init__(store)
        self.state = store.directory / "test-state"
        self.source, self.day, self.head = source, day, head

    def offer(self, version):
        if version.pending:
            return super().offer(version)
        if version.samples[-1].day >= self.day:
            return update.Offer("无需更新 · 已登记演练材料。", self.day)
        request = Request(self.day, "test-only-" + self.day, version.samples[-1].series, self.head,
                          ths.digest(self.source.read_bytes()))
        return update.Offer("仅使用本地测试响应。", self.day, request)

    def _arguments(self, req):
        return ["-Fixture", str(self.source), "-TestState", str(self.state)]

    def window(self, samples):
        prefix = "test-only-" + self.day
        if samples[-1].batch != prefix and not samples[-1].batch.startswith(prefix + "-"):
            return super().window(samples)
        item = samples[-1]
        index = json.loads(_read(item.path, item.anchor, 262144))
        directory = Path(index["output"])
        require(directory == self.state / item.batch and index["synthetic_test_only"] is True, "TEST_ONLY")
        result = ths.verify(directory, index["completion_sha256"], index["returned_result"], index["returned_sha256"])
        require(result["capture_execution_result"] == "PASSED" and result["synthetic_test_only"] is True,
                "synthetic_test_only_required")
        sample = result["sample"]
        history = explain_sample(sample, json.loads((directory / "request.json").read_bytes()),
                                 json.loads((directory / "response.json").read_bytes()))
        require(history["row_dates_raw"] == [item.day], "wrong_fixture_day")
        history.update(batch_id=item.batch, index_sha256=item.anchor, synthetic_test_only=True)
        earlier = super().window(samples[:-1])[1] if len(samples) > 1 else ()
        histories = (*earlier, history)
        return (theme_changes._compare(histories) if earlier else None), histories
