"""A fixed sample comparison for the demo window."""
from .progress import History, format_model_label


def example(now):
    history = History()
    history.model_label = format_model_label('gpt-6.2-sol', 'medium')
    history.clock.start(now - 18 * 60)
    history.record_report(now - 16 * 60, """**Task progress**
- [ ] T1 | Fix config loading | In progress | 35% | 0 | Normal | Config audit (On it) | — | Reproducing the failure
- [ ] T2 | Regression tests | In progress | 40% | 0 | Normal | — | — | Running tests
- [ ] T3 | Choose rollout scope | In progress | 60% | 0 | Normal | — | — | Comparing staging with a full rollout
- [ ] T4 | Build packages | In progress | 70% | 0 | Normal | — | — | Building release packages
- [ ] T5 | Update release notes | Pending | 0% | 0 | Normal | — | — | Waiting for test results""")
    history.record_report(now - 3 * 60, """**Task progress**
- [x] T1 | Fix config loading | Done | 100% | 1 | Normal | Config audit (Returned) | Legacy configs pass the regression test | Fix verified
- [ ] T2 | Regression tests | In progress | 40% | 0 | Trouble | Fixture audit (On it), CI audit (On it) | — | Isolating a flaky fixture
- [ ] T3 | Choose rollout scope | In progress | 60% | 0 | Normal | — | — | Checking staging coverage
- [ ] T4 | Build packages | In progress | 70% | 0 | Normal | — | — | Checking signed release packages
- [ ] T5 | Update release notes | Pending | 0% | 0 | Normal | — | — | Waiting for test results""")
    return history
