# UI checklist

<!-- Exercise 4 hands this in. Tick an item only when you have checked it, and replace
     the "how I checked" line with what you actually did. An unticked box is not a
     failure: it is a gap you then write into READINESS.md. A ticked box you cannot
     demonstrate at the defence is worse than an unticked one. -->

"Modern" is not a style. It is a short list of things a user notices when they are
missing: the screen tells you what is happening, you can get through it with a keyboard,
the text is readable, and nothing jumps around while it loads.

## Layout and typography

- [x] **One spacing scale and one type scale.** Sizes come from a small set of design tokens, not from numbers typed where they were needed.
  - how I checked: searched `src/static/` and `src/routes/admin.py`: no inline `style` attributes, and the sizes in `style.css` are defined once as design tokens and used by name (2026-12-06).
- [x] **Responsive at 380, 768 and 1280 pixels wide.** No horizontal scrollbar, no text running under another element.
  - how I checked: 7 screens (sign-in, main, search, My events, event form, notifications, admin) at 380, 768 and 1280 px; a script found no horizontal overflow and no overlapping text or controls (local app in headless Chromium, API answers faked in the browser, 2026-12-06).
- [x] **Nothing jumps while the page loads.** Images and cards reserve their space before their content arrives.
  - how I checked: lists keep a minimum height while loading. Layout shift with 3 events, 3 announcements and the API delayed 800 ms, at 380, 768 and 1280 px: at most 0.004 on the main page and 0.013 on admin (local app in headless Chromium, API answers faked in the browser, 2026-12-06). Longer lists still grow downward.

## The four states, on every screen

A screen that only handles "it worked" is a screen that lies to the user on the day it matters.

- [x] **Loading.** Something tells the user the app is working, within about 100 ms.
  - how I checked: pressed Refresh or submitted with a slow answer and read the page after 100 ms: events, search, My events, event form (free rooms), notifications and admin showed a loading text; start-up shows "Loading..." (local app in headless Chromium, API answers faked in the browser, 2026-12-06).
- [x] **Empty.** The screen says what this list is for and what to do next, instead of showing nothing.
  - how I checked: opened screens with empty lists: events, search results, announcements, My events, notifications, the free-room list and the three admin lists each say why they are empty or what to do (local app in headless Chromium, API answers faked in the browser, 2026-12-06).
- [x] **Error.** A sentence a person can read. Never a raw JSON body, never a stack trace, never just "Error".
  - how I checked: faked a 500 on six screens and went offline: each showed a readable sentence (local app in headless Chromium, API answers faked in the browser, 2026-12-06). With a real unreachable database, a signed-in reload showed "Something went wrong. Please try again." and a Try again button (screenshot below).
- [x] **Success.** The user can see that what they did took effect, without reloading the page to find out.
  - how I checked: signed up for an event with the keyboard: "You are signed up" appeared without a reload (local app in headless Chromium, API answers faked in the browser, 2026-12-05, repeated 2026-12-06, screenshot below). Other actions were not demonstrated.

## Keyboard and accessibility

- [x] **The main flow works with the keyboard alone.** Sign in, do the core action, sign out, without touching the mouse.
  - how I checked: sent only Tab, Enter and typed text: signed in, signed up for an event, signed out; the three POST requests were made (local app in headless Chromium, API answers faked in the browser, 2026-12-05, repeated 2026-12-06; the page was reloaded once before Sign out).
- [x] **The focused element is visible.** A `:focus-visible` outline that is not switched off.
  - how I checked: during that keyboard run all 15 focus stops matched `:focus-visible` and had an outline (local app in headless Chromium, API answers faked in the browser, 2026-12-05, repeated 2026-12-06).
- [x] **Text contrast is at least 4.5:1.** Name the tool you measured with.
  - how I checked: my own script applying the WCAG 2.1 luminance formula to computed colours in headless Chromium on the 7 screens: lowest ratio 4.76. Disabled controls, placeholders and hover colours were not measured.
- [x] **Every input has a label** a screen reader reads, not just placeholder text.
  - how I checked: script over the 7 screens found no input, select or textarea without a label (local app in headless Chromium, API answers faked in the browser, 2026-12-05, repeated 2026-12-06).
- [x] **The page has a correct `<title>` and `lang`.**
  - how I checked: read `document.title` and `lang` on the main and admin pages: "Lab Booking - Technical University" and "Admin - Lab Booking", both `en`.
- [x] **Touch targets are at least 44 pixels.**
  - how I checked: measured every visible link, button, input and select on the 7 screens at three widths: none under 44x44 px. For a checkbox the measured target is its clickable label (local app in headless Chromium, API answers faked in the browser, 2026-12-06).

## The model feature

- [x] **It shows that it is thinking.** A model call is slow and a free service may have been asleep; a frozen button is the worst possible answer.
  - how I checked: submitted a search with a 2.5 s answer: "Searching... smart search can take a few seconds." appeared within 100 ms (screenshot below, local app in headless Chromium, API answers faked in the browser, 2026-12-06).
- [x] **It shows when it failed,** and the rest of the screen still works.
  - how I checked: faked a fallback answer: the page showed "Smart search isn't available right now, showing keyword results" and the event list stayed usable (local app in headless Chromium, API answers faked in the browser, 2026-12-05, repeated 2026-12-06). Not tried against the real provider.
- [x] **The user can tell the model's suggestion from a fact.** It is labelled as a suggestion, not presented as data the app knows.
  - how I checked: faked a model answer: the filters it produced appear under the heading "Suggested filters" and can be edited (local app in headless Chromium, API answers faked in the browser, 2026-12-05, repeated 2026-12-06).

## Decisions

- [x] **Dark mode, or a written decision not to have one.**
  - what I decided and why: no dark mode. The app has one light palette whose contrast was measured; a second palette would double that work for this course project.

## Evidence

<!-- Screenshots of at least the four states of one screen, and of the model feature
     thinking and failing. A link to them is enough; they do not have to be in the repo. -->

The screenshots come from the local app with faked API answers, so the names in them are made up.

Events list: loading

![Events list: loading](ui/state-loading.png)

Events list: content

![Events list: content](ui/state-content.png)

Events list: empty

![Events list: empty](ui/state-empty.png)

Events list: error, offline

![Events list: error, offline](ui/state-error.png)

Model search: waiting

![Model search: waiting](ui/model-thinking.png)

Model search: failed, keyword results

![Model search: failed, keyword results](ui/model-failed.png)

Model search: suggested filters

![Model search: suggested filters](ui/model-suggestion.png)

Success after sign-up

![Success after sign-up](ui/success-sign-up.png)

Main page at 380 px

![Main page at 380 px](ui/main-380.png)

Event form at 380 px

![Event form at 380 px](ui/form-380.png)

Start-up with the database unreachable

![Start-up error](ui/startup-error.png)
