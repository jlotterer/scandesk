
```
git pull
docker compose up -d --build
```


To Install Spec Kit on This Repo
```
specify init --here --force --non-interactive --integration claude --script ps
```


These are outside the 23 findings but matter more for reuse than most of them:

There is no LICENSE file. Without one, nobody else can legally use or fork the repo. This is your choice to make; MIT and Apache-2.0 are the usual picks.
Add CI. A GitHub Actions workflow running pytest on each push; the tests already run offline.
Pin dependencies. requirements.txt has minimums only, so a fresh install next year may not match what you tested.
Add a contributor guide and a CLAUDE.md. The constitution already points to the latter, and it doesn't exist.
Suggested order
Amend the constitution to v2.0.0.
Apply the task and spec edits above to feature 002.
Implement 002's setup and P1 stories (T001–T016).
Create a small feature 003, "provider interfaces", as a no-behaviour-change refactor with the contract suite.
Implement the rest of 002 on top of it.
Do the repo-readiness items as feature 004 or alongside.


Check the inspector notice in a browser. The "Apply" suggestion from T008 is the one piece of Part A I have not seen running. Re-analyze a filed scan so the suggestion differs from its folder, and confirm the amber notice appears and Apply changes only the folder select.

Plan feature 003 (provider interfaces). It has only a draft spec. Run /speckit-plan, then /speckit-tasks, then /speckit-implement for specs/003-provider-interfaces. It is a refactor with no behavior change: storage and the classifier move behind interfaces, with a contract test suite.

Implement Part B of feature 002 (T016–T072). When 003 is planned, check that Part B's task paths match the file names 003 actually chose; they currently assume app/classifier.py, tests/fakes.py and tests/test_storage_contract.py.

Repo readiness, any time. These are independent of the features: a CI workflow that runs the tests on each push, pinned dependency versions, a contributor guide, and a CLAUDE.md. Also, docs/BUILD.md currently holds pasted notes from our earlier conversation, which you may want to clean up before the repo goes public.