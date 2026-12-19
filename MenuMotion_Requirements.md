# MenuMotion — Requirements and Workflow

For technical detail, see [the implementation plan](docs/Implementation_Plan.md) and [the architecture](docs/MenuMotion_Final_Architecture.md).

**Status:** working draft, updated 2026-11-12 (owner review of the flow mockup: billing without estimates, optional research page, per-scene approval).

## 1. What MenuMotion is

MenuMotion turns a research project into something people can watch and explore.

A researcher uploads their paper, plus any data, figures or notes they have, and tells us what they want. MenuMotion then drafts the result for them to review. Depending on the request, that can be:

- **a short video** that explains the research (up to 3 minutes), with or without a voiceover
- **an interactive lab**: a web page where readers explore the research hands-on. They can change settings with controls such as sliders, buttons and menus; rotate, zoom and move around a 3D scene; and click or drag objects in the scene directly. Charts and animations respond straight away, and guided chapters walk readers through the key ideas. Each chapter is either a 2D view (charts and controls) or a 3D scene; MenuMotion suggests which, and the researcher can switch any chapter in round 1. The researcher never has to choose a technology.
- **a research page** that summarises the work, if they want one

AI does the heavy lifting: reading the paper, proposing a storyboard, and producing animations and charts. **The researcher stays in charge.** Nothing is published until they have reviewed it and said yes.

## 2. The researcher's instructions decide everything

Researchers can upload whatever they have. Their **instructions** are what count: a short note saying what they want made.

| The researcher asks for… | They get…                                                                                                                                                                               |
| ------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A video                  | A narrated video, with their own recording or an **AI voice** that reads their script aloud (marked "AI voice" in the video); otherwise a **silent animated video** with on-screen text |
| A lab                    | An interactive lab built from their data or model                                                                                                                                       |
| Both                     | A video and a lab that tell the same story                                                                                                                                              |
| A research page          | A page that summarises the work. If no details are given, it is a simple page with the key points.                                                                                      |

If the instructions are missing or unclear, MenuMotion **stops and asks**: _"We couldn't find instructions in your upload. What would you like us to make?"_ The researcher doesn't need to upload again. They answer right there on the screen:

- tick what they want: **video**, **lab** and/or **research page** (the page is ticked to start with, and they can untick it)
- write a few lines for each, such as what it should show and who it is for (optional for the page)
- choose the video length (60 to 180 seconds); without a voiceover the video is silent, unless they choose an AI voice before approving

If an instructions file was uploaded but leaves something out, the same form appears already filled in and asks only for what is missing. Whatever the researcher types is saved with the project, just as an uploaded file would be. Round 1 starts only when the researcher presses **Start round 1**, never by itself.

MenuMotion fills in what it can tell with confidence and asks only about the rest. An AI reads every uploaded data table and decides what it holds (recorded data, model output, or both in one file), the units of its numbers and which figure it belongs to. Each decision is shown in a short "We filled these in for you" list with the reason, and the researcher can change any of it. When it truly cannot tell, it asks. It never changes the data, and the researcher's own answers always win.

## 3. How it works, step by step

1. **Upload.** The researcher uploads their paper and any extra files, plus instructions.
2. **Check.** MenuMotion reads everything and lists anything missing or unclear. The researcher fixes those items on a single screen, where each problem links to the exact spot to change.
3. **Review in three rounds.** Each round adds more detail, and each is quicker and cheaper to change than the next. The researcher can edit anything directly, or write requests such as _"make this scene shorter"_, and send them together with **Submit changes**. Each AI change touches only the item it was asked to change, and the researcher can accept or reject each one.

   | Round                     | Video                                                                             | Lab                                                                       |
   | ------------------------- | --------------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
   | **1. Written storyboard** | Each scene described in words: what is shown, what is said, and how long it lasts | Each chapter described in words: what readers explore and what they learn |
   | **2. Rough storyboard**   | A simple sketch-like picture per scene, played in order with the narration timing | A simple picture of each chapter                                          |
   | **3. Animation preview**  | The real animation at low quality, so movement and timing can be checked quickly  | A working version of the lab to try out                                   |

   **The look of each scene.** Before round 1, MenuMotion looks at each figure in the paper together with the researcher's instructions and suggests a style for it: a **3D animation**, a **graph** of the measured data, a **2D animated diagram**, or a mix of these. The researcher's own words come first (for example _"Figure 1 (3D Animation)"_); the picture only fills gaps, and if the two disagree both are shown. A figure that mixes an animation and a graph becomes two short scenes, one after the other. Round 1 shows the chosen style for every scene, and the researcher can change it.

   Every statement points back to where it came from in the paper or data. Changing something in an early round is cheap, so most decisions are made before anything detailed is produced. The video and the lab are shown side by side. Round 2 is clearly marked as a quick sketch preview, not the final look.

4. **Approve.** In round 3 the researcher approves each scene (and can unapprove it again). A change re-renders only what changed. When every scene is approved, the researcher approves the whole preview.
5. **Produce.** MenuMotion creates the final high-quality video, the finished lab and the page (if requested), showing progress for each scene. If the researcher closes the page, they get an email when it is ready.
6. **Final review.** The researcher watches and checks the finished result, and sees the research page here for the first time. They can ask for one scene to be redone without starting over: a text or timing change is redone straight at final quality, while a change to the animation goes back through a quick preview for them to approve first.
7. **Publish and download.** Only after final approval can the work be published or downloaded.

## 4. Honesty about what is real

Every scene, chart and lab result carries a clear label:

- **Recorded data**: comes directly from the researcher's measurements
- **Model output**: comes from a simulation or calculation
- **Illustration**: a drawing or animation that explains an idea; it is not evidence

Viewers can always tell measured results from simulations and pictures. If a number in the paper doesn't match the researcher's own data, MenuMotion raises a warning and blocks approval until it is resolved.

## 5. Rules we follow

- **The researcher has the final say.** AI output is never approved automatically. Any change to a scene means it must be approved again.
- **Every claim is traceable.** Each scene shows which page, figure or data file it is based on.
- **Unpublished work stays private.** A paper's text may be sent to an AI service only if that service doesn't train on it or keep it. (The local version, which runs on the researcher's own computer, accepts any paper; this rule applies once MenuMotion is hosted.)
- **Uploaded code is stored, not run.** Researchers can include their own simulation code so it is kept with the project, but MenuMotion does not run it. Labs use simulations we have built and checked ourselves.
- **You pay for what you use, and you can always see it.** Each step is billed when it runs. The project always shows what has been billed so far, and a billing page lists every charge, step by step, in money. There are no estimates beforehand and no spending limit. More revisions mean a higher bill, so nothing is hidden.
- **Labs are kept safe.** The interactive lab runs in a protected space on the same website, so it can't reach anything else on the site.

## 6. What the researcher receives

- The final **video** (if requested), with captions
- The **interactive lab** (if requested), as a link that can be shared
- The **research page** (if requested)
- A private record of **where every claim came from** and **who approved what, and when**, so the work can be checked and recreated later. Only the researcher sees it.

## 7. What the first version covers

- **First research area:** micro/nano-motors (tiny self-propelled particles). The first real paper is _Magnetic Control of Tubular Catalytic Microbots_.
- **Pilot video length:** 180 seconds (videos can run from 60 to 180 seconds).
- **3D animation and the lab** are both included in the first version.
- **Runs on one computer for now.** The first version runs locally for a single user. Online accounts, public hosting and cloud computing come when we launch.

---

**Core principle:** we automate production, not scientific judgement. AI drafts the work; the researcher remains responsible for accuracy and gives the final approval.
