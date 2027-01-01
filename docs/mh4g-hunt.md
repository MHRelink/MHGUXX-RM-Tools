# MH4G hunt verification

Use a disposable offline profile with a copied save. Copy examples/zz-hunt-observe into its runtime_mods folder, set the species in main.lua and the dependency in mod.ini, and enable it after the test port. Never include the observer in a release stage. Start one Quickhunt per log and close Relink normally.

    python -m rmtool ports mh4g black-gravios --hunt-log game.log --expected-hp 9154 --json

Supply an independently observed initial HP for the specific quest roll. The number above is an example. Individual rolls vary. This check cannot establish that a test used unmodified scaling or no player assists. Record the profile settings and assistance separately.

- Use MODEL_READY (51) as the initial HP sample. DAMAGE (23) is a request. Sum resolved HP loss from DAMAGE_RESULT (53), fourth argument.
- PART_STATE (34) packs eight counters plus separate broken and reward masks. A flinch alone does not prove a break. For a sever also check the dropped tail or a carve.
- HUNT_RESULT (55) tracks a terminal action. Record positive HP, trap occupancy, tranq use, reward UI and a return to town separately for a capture. Preserve the evidence for kills too.
- An emact request marks forced action coverage. The per-attack beam counts only record native calls. Check timing and contact with separate events. An interrupted windup should have no late hit.
- If the game was closed early, the report may describe a partial fight. A successful command does not certify quest completion.

## Disposable Black Gravios lab (offline, MHGU 1.4.0)

From the checkout, create a new data root outside release staging. Only use a copied save, disabled networking and an isolated control file. The tool does not launch a game or select a live profile.

    python -m rmtool ports mh4g black-gravios --new-lab /tmp/bg-lab --offline-copy
    python -m rmtool ports mh4g black-gravios --assist /tmp/bg-lab --offline-copy --protect --aim tail --attack --seconds 60 --stop-hp 850

Between commands, copy the trial module into the generated runtime_mods directory. Launch the isolated copy with Quickhunt 12000261 and control.txt in the lab root. Start the second command in combat. The marker, quest, actor and HP checks guard against unintended writes. Creating a file named stop in the lab stops input. Close the game after the test. Avoid loading another quest while controlling the first. A stop threshold checks snapshots, so queued attacks can still land.

Protection restores lost HP and sharpness and refreshes a short invulnerability timer. Aim moves the hunter toward chest, head or tail. Attack emits controller inputs. The assist log records selected actions and the observed reaction parameters. Add --scale 2 or --scale 3 only at creation for a separate damage experiment. Eligible requests above 2500 HP are capped at 500. Scaling remains enabled for that disposable profile until discarded. Never redistribute the observer or profile.

### Same-area Black Gravios and Gravios trial

Start from a built Black Gravios data root and use two fresh lab paths. Pass the parent of `04_assets` to `--root`, or set `MH_PORT_ROOT`. Both commands copy the port into the lab and enable the observer. Keep the copied save and offline configuration separate from the release stage.

    rmtool ports mh4g black-gravios --root ROOT --new-lab LAB-A --offline-copy --pair-stage STAGE --json
    rmtool ports mh4g black-gravios --root ROOT --new-lab LAB-B --offline-copy --pair-stage STAGE --normal-first --json

Run Quickhunt 12000261 once per lab. Check `pair_order` against the two spawn slots, then verify both monsters appear. The second spawn comes from `b_m17em082_00` in GU quest `q0010715.arc`. Keep the added point first in the ARC and the EXT last, since appending the point can send Quickhunt to quest 1. The alternate order swaps the EXT slots and corresponding QDL labels together. The hunt target stays 261. Only the lab's quest ARC and loose EXT and QDL change in the copied port.

The observer records ordinary Gravios (ID 5) events 1 and 51 with a fixed tick of zero. These events do not reset the Black Gravios (ID 261) counters. Verify the species on each event before comparing HP. The paired profile supports observation only and rejects `--scale` and `--assist`. Keep both profiles out of release packages.

Wrap an isolated launcher with bash examples/hunt-watch.sh trial.log COMMAND to produce trial.status next to the log. Set MHGU_CONTROL to a host-writable file. A recorded TERM, incomplete status or nonzero launcher result disqualifies the run even if SDL closed normally. Retain both files. Exit 143 alone does not identify the sender.

The raw net_gap is preserved. For quest 12000261 the 1/34 → part 0 flinch → 10/189 → 10/167 pattern can account for a 150 HP drop outside event 53. Compare actor table +240 and quest rank to the observed loss before accepting the classification. Other gaps stay unexplained. Verify audio by comparing PCM submissions with heat hits and a separate listening test.

## Motion timing and recordings

A staged port now compares durations for matching, bound LMT 67 and PSL 2 entries. Slot 4 + bank is motion and slot 18 + bank is effects. Compare populated entries only. The tables need not have equal lengths. The LMT duration is at record +8 and the PSL duration at +0. Verify loop policy, displacement at cycle boundaries, and the exit action in game. A successful duration check cannot establish any of these.

Use a fresh named Relink burst for each camera take, for example `burst 540 volley` in the disposable control file. Wait for the last save, exit normally, and keep the status file.

    python -m rmtool ports mh4g black-gravios --hunt-log e.log --burst lab/shots volley 540 --json

The index checks unique frame numbers, sequence length, and PNG header dimensions. Writes can complete out of order. Encode in numeric order. Cue indices are approximate counts of completed writes, not sample-accurate audio timestamps. Review footage against the visible muzzle and vent, distinguishing submitted audio, hit checks, and actual hunter contact. A short take may have no burst. Retain the full log for events outside its range. For a controlled action report the forced input and any hunter protection. Label rebuilt audio separately from live audio capture.

## Check one forced motion

Run `python -m rmtool ports mh4g black-gravios --hunt-log run.log --motion-trace run.pose 792 124 --json` for bank 3 clip 24. Use a fresh log with exactly one `[rm:zz-motion-lab] lab motion 103 -> 792` event. Record one sample per line, e.g. `(1, 19) 792 31.0 (100, -296, 900)` for action, motion ID, frame and position. The parser checks the observed start, intermediate samples and end, rejects rewinds or a second segment, and reports the largest sampling gap. Pair the pose file with that run. Check the next action separately. Exclude overrides from AI coverage and keep the test module out of the ZIP.

Slots 16 and 17 must resolve to PEL entries. Compare the muzzle, projected beam and ground impact separately with a known good capture. A hot muzzle, sound submission or attack call alone cannot verify a visible ray.

For MH4G em041 clip 2/46, follow requests 216 and 217 from MSS into SREQ v8. In this bank the group index is at row +30. Match selector 70 inside group 0 of SNDB v11 to em038_se_smoke. Check play and stop at 122 and 153, pitch −100 cents and gain −3 dB. The trace reports smoke216 separately from the older gas cue. PCM submission cannot establish audibility or stop timing.

With a private PEL, retain the original em005_00c and em005_00u in the ARC. Replacing the original tables lost the long bright beam in 7/73 while attack 26 and all four sounds still fired. For a side view with 2790 cm placement, 62 degrees and camera yaw 3050, run `python examples/check-beam.py shots/keep_11?.png` with Pillow. This checks for a continuous bright span in the expected region at 1280×720. Other views, explosions and exposure changes can give misleading results. Inspect the images before accepting a build.

## Inspect action transitions without a memory sampler

Enable MHGU_EMTRACE=1 and MHGU_MOTRACE=1 with the observer in a single-monster offline profile. The logs have no monster identifier for setmo. Do not use a multi-monster scene. Capture one quest per log, including normal shutdown. Run from the tools checkout.

    python -m rmtool ports mh4g black-gravios --hunt-log run.log --motion-index --json
    python -m rmtool ports mh4g black-gravios --hunt-log run.log --expect-handoff 10/161 3/24 124 --json

The second command requires exactly one matching clip, frame updates and a subsequent layer 0 selection at the expected end. The next setmo entry reports the outgoing clip's length. Motion values are hexadecimal. The action is the low byte followed by the second byte. The trace clock uses tenths of a millisecond. Duration includes holds and host stalls. Check the next action and video, especially when the engine sets two clips in one update.

For a controlled comparison run 10/161 without the helper first (3/25, end 148). Only in a disposable test folder, compile examples/zz-motion-lab/lab.c with the ABI 17 headers, copy mod.ini beside lab.dll, and enable zz-motion-lab after black-gravios. Send `emact 10 161` once and let the next action start before quitting. This can also change the hunter camera. The helper intercepts the first matching 793 selection for actor 261 and changes it to 792. Re-launch to reset it. Do not include this module in the port or enable it on a personal save. The check verifies playback and handoff, not natural selection.

    x86_64-w64-mingw32-gcc -shared -Os -s -I"$SDK" examples/zz-motion-lab/lab.c -o "$LAB/runtime_mods/zz-motion-lab/lab.dll"

For a wider view, build the same example with `-DTRIP_RECOVERY` and compare `emact 10 148 5` with and without the probe. The original sequence is 3/3 → 3/5 → 3/7. The probe substitutes only the final 775 selection with 792. Keep the camera rolling for at least nine seconds and issue no other action until the transition is recorded. Check `--expect-handoff 10/148 3/24 124`. Compare the next selection, actor position, pose and duration with the baseline. A long 1/19 hold is unsuitable for measuring natural clip exit. The first ten seconds of this test include a knockdown and looping hold before the recovery.

Use ConfirmExit = Off only in the copied lab configuration if the harness sends sdlquit unattended. Otherwise confirm the exit in the menu. Always wait for the process to finish before reusing a control file or profile.

### Gravios source and beam controls

Run `rmtool ports mh4g black-gravios --json`. Compare source_clip_frames from the em041 archive (shared em040 bank) with source_commands from the fingerprinted JP 1.2 update. A null frame count means no clip found. An empty 3/24 command list means no direct opcode-zero reference in this actor's table. Computed selections and shared handlers remain outside the scan. Unknown revisions skip command decoding.

The group 10 dispatch at 0x7f07f0 selects 3/3, 3/5 and 3/7 for action 148. Check the unmodified ending with `--expect-handoff 10/148 3/7 82`. Action 161 reads the byte at actor +0x78bf and selects 3/25 when zero or 3/114 otherwise. Neither route establishes a natural 3/24 trigger.

For motion 558 the source frame-100 call selects family 50, entry 2, mask 0x10. Keep projectile PEL tables intact and give the imported effect a separate free PSL channel. Compare the same side view with private emitters disabled and with GU emitters disabled in separate disposable copies. Use examples/check-beam.py on consecutive frames. A bright line in the combined run alone cannot identify the source. Restore the untouched built module before acceptance.

### Shell 13 body trace

On the fingerprinted MH4G JP 1.2 executable, compare source_commands.beam (frame 100) with source_commands.projectiles (frame 105). The two calls at 0x7ef088 and 0x7ef0b0 select 45 plus **one** of 46 or 47. The type byte at +0xfd selects an eight-byte row via 0xc46270. Resolve family 50, index 17 through the effect directory. The actual suffix is 202. Check source_projectile_models against em041.arc. The model passes use ef_em040 group 6.

The GU 1.4.0 template selects projectile 111. Follow the shell 13 XFS EffectLists dependency and group 2 entry 150 in that specific PEL. Changing actor slot 17 alone leaves the projectile looking at 00u. For the local v0.8 variant the embedded shell points to 01u, with an independent 803 EFL and 804 MOD/MRL pair. The stage report checks beam_models when 803 is present. Inspect actual XFS and PEL references separately. Test both load orders and ordinary Gravios. A same-scene test is still needed for shared shell names.

For a disposable GU EFL in an isolated lab, use `rmtool.gravios.select_emitters(efl, [4, 9])`. This copies only reference rows and shifts the joint index table, preserving block offsets. Rows 4, 5, 6 and 9 all point to mask offset 1056 in the original em005_00_000. Clearing the mask on row 5 also removes the beam. Compare three views with the same camera and pose: GU 4+9 alone, converted 4+9 alone, and the private shell with the template EFL suppressed. Never distribute the diagnostic archives.

### Portable Xianjue FX workflow

Use the Relink SDK's Xianjue scene backend with a dedicated attachment adapter per port. The local build-port helper reads ports/<module>/xianjue.json. Set MH_XIANJUE_ROOT to a Relink checkout's sdk/runtime-mod/examples/xianjue-fx if it is outside the workspace. Keep the checkout license and example notice. Both native libraries compile the same core. Only the portable 768 × 644 atlas is shipped. No Vulkan layer or optional Effekseer export is needed.

1. Trace the source projectile separately from the attachment. Keep input geometry, material conversion and hit timing independent of the scene renderer. Record the motion id, action guards, bone ids and phase markers. Do not drive effects with elapsed wall time.
2. For Black Gravios, 558 = 2/46. The config contains charge 29, ray 100, vent 122, burst 140, end 156. These are adaptation windows, not a universal 4G layout. Use the guarded beam actor to sample joints 1–6, check the bone owner, and read camera matrices only on the supported MHGU 1.4.0 build. Restart history when the clip loops or changes actor. Avoid a new monster controller for an existing port.
3. Validate the built stage with `rmtool ports mh4g black-gravios --stage STAGE --json`. The configured recipe requires a native atlas of exactly 1978368 bytes and both license files.
4. In the disposable lab test one actor at a time, then a non-target actor. Compare the complete run with a disposable copy whose monster EFL masks are zero. Retain the original stage for packaging. Preserve sequential PNGs, the log and process exit status until the video is checked.
5. Run `rmtool ports mh4g black-gravios --hunt-log RUN.log --check-xianjue --burst SHOTS PREFIX COUNT --json`. The new option checks the whole log for at least one ordered cycle of body submissions. Route 8, a nonempty triangle batch within 6144 vertices and result 0 indicate scene acceptance. Inspect frames separately for visibility, occlusion, alignment and the gap between guest frame and output image. A submitted frame alone cannot prove rendering. Interrupted cycles may occur between complete cycles.

### Xianjue playback diagnostics

Use one game session per log. Append `actor=%08x cycle=%u` to each stage message. Keep the cycle ID stable for a single playback and assign a new ID on restart. The checker follows each actor independently, even when two actors use the same cycle number. Legacy logs without either field are checked as a single stream. They cannot establish actor identity. Mixing formats in a session fails validation.

The `xianjue` JSON report separates three outcomes.

- `cycles` contains complete charge, ray, vent and burst sequences in completion order. A stage that first submits after its marker but inside its window records `delay_frames`. This measures the difference in motion frames. Check captured images before inferring a rendering stall.
- `interrupted` contains partial sequences closed by `XJFX stop=interrupted actor=%08x cycle=%u`. Emit this once when a playback stops after stage 1, 2 or 3. An idle actor or a completed burst needs no stop message.
- `truncated` contains partial sequences still open at the end of the log. A recording can end mid-attack. Keep these rows for review and exclude them from the complete count.

At least one complete sequence is required. A missing or repeated stage, a restart without an interruption record, an out-of-window frame or a failed submission fails the check even if another sequence completed. Use the reported line number and actor to locate the first violation. To catch errors after a stage's first submission, log those failures in the same stage format.

### Black Gravios shell 13 branch audit

Run `rmtool ports mh4g black-gravios --stage STAGE --json` against an unpacked data root. The stage check reads GU 1.4.0 shell 13 by ARC path and resource kind. The shell XFS and its FUP share a name. Inspect `beam_branches` for both parameter paths and follow the private `em005_01u` PEL group 2 entries.

| Shell parameter | PEL ID | Private EFL | Emitter 9 alpha pair |
| --- | ---: | --- | --- |
| Original `em005_00_13_ef001` | 150 | `em005_01_803` | 40, 40 |
| Private `em005_01_13_ef002` | 151 | `em005_01_806` | 30, 30 |

Both effects use emitters 4 and 9, draw group 0, the private 804 mesh and material, and the 805 texture. The alpha values distinguish otherwise similar effects if someone copies the first branch over the second. Retain the original 00 shell parameters, including `ef002` with ID 150, and the stock 00u entry 150 pointing at 00_000. Only the embedded shell's second effect reference selects the private parameter.

Version 1.0 and later require both branches, even if every new member is missing. Earlier single-effect stages such as 0.9 report only `ef001` unless a private second parameter or 806 member is present. `beam_models` continues to describe 803. These checks establish archive wiring. Use a live run to verify which branch is selected, whether it draws, and how ordinary Gravios behaves in the same scene.

### Check shell ownership in a live run

On GU 1.4.0 both variants request type 111. A modified root under the public name can change the ordinary Gravios beam if Black Gravios loads first. Keep the 00 XFS byte-identical. The v1.0 stage report checks its digest and allows the 01 root to differ only at the effect parameter and PEL fields. The port switches the individual projectile to 01 through the native resource setter. The shared manager cache stays on 00.

In a separate offline launch for each test, set MHGU_EMACT_SPECIES to hexadecimal 105 for 261 or 5 for ordinary Gravios. On a side view, first select action 2/3 and then 7/73. Include a front view if the target leaves the firing arc. For the paired lab check the two MODEL_READY events and their HP in the report. With both actors present, avoid using the single-monster motion index.

    rmtool ports mh4g black-gravios --hunt-log normal.log --expect-shell 5/1 --json
    rmtool ports mh4g black-gravios --hunt-log beam.log --expect-shell 261/1 --check-xianjue --json
    rmtool ports mh4g black-gravios --hunt-log follow.log --expect-shell 261/2 --check-xianjue --json

Each repeatable expectation requires both a positive MODEL_READY and a matching logged projectile. The checker rejects a fallback, an actor switching species, a lookup release failure or a private binding on ordinary Gravios. The actors and counts under shell13 describe instance selection. Review captured frames for visibility. Untagged 0.9 logs cannot provide this evidence.

GU selects the second body by comparing the head and neck flinch counter in part slot 5 to a rank-dependent threshold. The test quest uses 2. A counter set in a disposable copy tests selection only. It cannot demonstrate natural damage, break rewards or AI frequency. A valid Xianjue submission at motion frame 100 can precede a cancelled launch at 105. Check the actual shell and the attack log separately. When GU cancels before launch, neither smoke 216 nor an additional attack at frame 140 should fire.
