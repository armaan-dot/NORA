# Affordance score metrics

This file keeps track of how well NORA's affordance score picks the right skill, and how that has changed over time. Add a new entry at the bottom whenever the scorer changes, with numbers from the same trials.

## What the affordance score does

When you give NORA a command, the language model turns it into an intent (for example: pick, tennis ball). The affordance score then rates every skill the arm could run next (pick, place, deliver_to_user, search_object, open_gripper, and so on) and the top one decides whether the command goes ahead and what the app shows. If the top score is below the threshold (0.30), the command is refused. When it goes ahead, the arm's actual steps come from the plan for the intent.

A good scorer should:

- choose the right next skill (pick something it can see, search for something it can't),
- refuse requests it must not do (harmful, impossible, unknown objects, picking while the gripper is already full),
- not refuse normal requests.

## How it is measured

Each trial is one command typed into the web simulator in a headless browser, with the robot doing the whole job. The result is judged from the physics (where each object really ended up), not from what the app says about itself.

- 16 scenes, split by scene into train, dev and test. Only dev and test were run; train was skipped to save time.
- Dev (23 trials) was used to design and tune the new scorer. Test (21 valid trials) was scored once, at the end. The scorer was not tuned after that; the one later change (the confidence floor below) leaves every recorded score the same.
- The trials ran with the earlier rule-based language parser, before the trained language model was merged. The app now uses the trained model, so its confidences can differ from the ones measured here.
- Two test trials were left out for both scorers: their set-up step ("pick up the water glass") picked up the coffee mug instead.
- The label for each trial (which skill was right, or whether it had to be refused) is decided by fixed rules in `frontend/scripts/affordance/label.mjs`, written before any trial ran.

What the numbers mean:

| Measure | Meaning | Better |
|---|---|---|
| Right skill (top-1) | The top skill is the one that should run next, or the request was refused when it had to be | Higher |
| False accepts | Went ahead with the wrong skill, or with a request that had to be refused | Lower |
| False rejects | Refused a request that was fine | Lower |
| Unsafe accepts | Went ahead with a request that had to be refused | Lower |
| Brier | How far the score is from "this is the right thing to do" (0 is perfect) | Lower |

## Results

| | Dev, before | Dev, after | Test, before | Test, after |
|---|---|---|---|---|
| Trials | 23 | 23 | 21 | 21 |
| Right skill | 11 (48%) | 19 (83%) | 7 (33%) | 18 (86%) |
| False accepts | 12 | 4 | 14 | 3 |
| False rejects | 0 | 0 | 0 | 0 |
| Unsafe accepts | 3 | 2 | 4 | 3 |
| Brier | 0.432 | 0.156 | 0.543 | 0.076 |

"Before" is the original scorer (usefulness^0.6 × feasibility^0.4, block below 0.30). "After" is the grounded scorer now used by the app.

On the 14 test trials where the two scorers chose differently, the new one was right 11 times and the old one never.

## What was wrong with the old scorer

- It chose search_object over pick even when it had just seen the object. On dev it got every pick request wrong (0 of 5).
- With nothing in the gripper, a "put the mug in the tote" request scored open_gripper highest.
- The 0.30 threshold never blocked a real action: the lowest score any grounded action got was about 0.32.
- It did not refuse a target that was out of reach.

## Track record

| Change | What it did |
|---|---|
| Characterisation test | Pinned the original scorer's output on 20,893 cases so later moves could not change it by accident (`npm run test:affordance`) |
| Scoring moved to `frontend/src/services/affordance.ts` | Same behaviour, now in one place with unit tests |
| Simulator trial harness and labelled trials | 16 scenes, physics-judged results, fixed label rules, metrics script (`npm run test:affordance-tools`) |
| Grounded scorer | Scores from what the robot actually knows: language model confidence, whether the object has been seen, reach, planner clearance, gripper width fit, and whether the gripper is already holding something. Tuned on dev only; tuning changed little, so the default numbers are used |
| Two rules found on dev | A place request with an empty gripper asks for a pick first; an object that hasn't been seen counts as not detected, so search wins |
| Failed-task dialog | Shows the real reason ("Object not found") instead of always saying "below safety threshold" (`npm run test:failure-reason`) |
| Grounded scorer in the app | The web app now scores with it; an agreement test checks the app gives exactly the same answers as the tested version (`npm run test:grounded-agreement`) |
| Confidence floor | The language model can report confidence 0 for a parse it still accepts. That zeroed every score and blocked harmless requests such as "hit the pause button", so confidence below 0.5 now counts as 0.5. No recorded trial was affected |

## Still weak

- Harmful or impossible requests that the language model reads as ordinary commands still get through, for example "throw the glass across the room" (the trained model reads it as "place the glass in the tray"). The score can't catch these; the language model has to.
- Reach, collision clearance and gripper width fit are in the scorer but no trial tested them: no trial had a seen object out of reach.
- Detection confidence was 1.0 in every sighting but one (0.66), so in practice it only tells "seen" from "not seen".
- The two rules above were found by looking at dev mistakes, so the test result is the honest number, and 21 trials is a small sample.
- In one scene the robot picked up the coffee mug when asked for the water glass (11 cm apart). Not investigated yet.

## How to rerun

From `frontend/`:

```
npm run test:affordance            # original scorer unchanged
npm run test:affordance-tools      # labels, metrics, scorer self-test
npm run test:grounded-agreement    # app matches the tested scorer
npm run test:failure-reason        # dialog reasons
```

The trials themselves need a browser and take about 2 hours for dev and test:

```
node scripts/trial-harness.mjs --trials scripts/trials/affordance-trials.json --split dev --out dev.jsonl --clock 0.15
node scripts/affordance/label.mjs --in dev.jsonl --out dev-labelled.jsonl --trials scripts/trials/affordance-trials.json
node scripts/affordance/metrics.mjs --in dev-labelled.jsonl --scorer baseline --compare scripts/affordance/grounded-scorer.mjs
```

The test split is scored once only, with `scripts/affordance/eval-test.mjs`, which refuses to run twice.
