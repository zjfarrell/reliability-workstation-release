"""Generated edit/restore sequences keep the complete project history recoverable."""

from copy import deepcopy
from tempfile import TemporaryDirectory

import pandas as pd
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from projects import ProjectStore, new_project


class ProjectHistory(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.directory = TemporaryDirectory()
        self.store = ProjectStore(self.directory.name)
        self.document = new_project(
            "Stateful lab", pd.DataFrame({"Time": [10.0], "Status": ["Failed"]})
        )
        self.revision, _ = self.store.save(self.document, 0)
        self.history = {self.revision: deepcopy(self.document)}

    @rule(
        time=st.integers(min_value=1, max_value=100000),
        name=st.text(alphabet="abcdefgh 012345", min_size=1, max_size=20),
    )
    def edit(self, time, name):
        self.document["name"] = name
        self.document["datasets"][0]["rows"][0]["Time"] = float(time)
        self.revision, _ = self.store.save(self.document, self.revision)
        self.history[self.revision] = deepcopy(self.document)

    @rule(data=st.data())
    def restore(self, data):
        previous = data.draw(st.sampled_from(list(self.history)))
        self.document = self.store.load(previous)[0]
        self.revision, _ = self.store.save(self.document, self.revision)
        self.history[self.revision] = deepcopy(self.document)

    @invariant()
    def all_versions_remain_recoverable(self):
        assert self.store.load()[0] == self.document
        for version, expected in self.history.items():
            assert self.store.load(version)[0] == expected

    def teardown(self):
        self.directory.cleanup()


TestProjectHistory = ProjectHistory.TestCase
TestProjectHistory.settings = settings(
    max_examples=15 * (settings().max_examples // 100), stateful_step_count=15, deadline=None
)
