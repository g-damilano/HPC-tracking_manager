# GF Workstation — operator demo acceptance

This is a user-task check, not a native HPC installation or scheduler qualification. Use the current verified `gf-python` in a Linux/SSH-compatible interactive terminal with Python 3.9+ and curses. The observed replay uses Python 3.13.5. Use a window of at least 80 columns by 24 rows; 120 by 32 is useful for the resource columns. The demo creates its own disposable files and uses a fake scheduler.

```sh
python3 gf-python --dashboard-demo
```

Start a fresh demo for each task if you need the original fixtures. The following are expected outcomes, not evidence of actual human acceptance. All operations remain inside the interface; `Q` exits.

| Task | Actions | Acceptance observation |
|---|---|---|
| Monitor calculations | Start on Jobs. Press `F` for Active; select a job with arrows; press Enter; Esc returns. | See the queue, requested/used resources and observation age. Recognize that imported status is not live. The selected job and filter survive return. |
| Prepare a batch | Press `2`; Enter opens Files. Press `/`, type `new_`, Enter; `B` adds the visible inputs. `M` shows selected inputs. Esc returns to the draft; `V` reviews. | Only the intended two files are selected; resources and exact changes are visible. No job is submitted during review. |
| Submit the reviewed batch | In Review, press `S`, type `SUBMIT` and Enter. | The simulated acceptance and history outcome appear; the interface returns to Jobs. New jobs have submission receipts, not invented execution results. |
| Create and apply a preset | Press `3`, then `A`; select Cores with arrows, Enter, Ctrl-U, type `8`, Enter. Press `W`, type `SAVE`, Enter. Select the new preset and Enter to apply. | Save changes the simulated library only. Apply changes the draft explicitly, without submitting. |
| Investigate uncertainty | Press `5`; select `scan_03.com`, Enter. Scroll through detail and Esc to return. | The reason is acceptance unknown; the guidance says not to retry or clear a guard. No scheduler or history repair is attempted. |

Record for each task: completed / incomplete; where you got stuck; which information was missing or hard to see; unexpected state changes; number of external commands (expected zero after launch); optional time and unnecessary interactions. Do not convert an automated key sequence into a claim of human usability. Manual monitoring against a real PBS host is not part of this demo; N1–N5 remain held pending separately authorized site evidence and qualification.
