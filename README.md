<p align="center">
  <img src="docs/images/hero.jpg" alt="Middagsro: the week's dinners, the meal plan and the shopping list on three phones" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Dinnsen/ha-middagsro/releases"><img alt="Version" src="https://img.shields.io/github/v/release/Dinnsen/ha-middagsro?style=flat-square&label=version&color=0e2a8a"></a>
  <a href="https://github.com/Dinnsen/ha-middagsro/releases"><img alt="Beta" src="https://img.shields.io/github/v/release/Dinnsen/ha-middagsro?include_prereleases&style=flat-square&label=beta&color=7c3aed"></a>
  <a href="https://github.com/Dinnsen/ha-middagsro/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/Dinnsen/ha-middagsro/total?style=flat-square&label=downloads&color=0e2a8a"></a>
  <a href="https://hacs.xyz"><img alt="HACS" src="https://img.shields.io/badge/HACS-custom-41BDF5?style=flat-square"></a>
  <img alt="Home Assistant 2026.1+" src="https://img.shields.io/badge/Home%20Assistant-2026.1%2B-18BCF2?style=flat-square&logo=homeassistant&logoColor=white">
  <img alt="Quality scale: Platinum" src="https://img.shields.io/badge/quality-platinum-7f8c99?style=flat-square">
  <a href="https://github.com/Dinnsen/ha-middagsro/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Dinnsen/ha-middagsro/tests.yml?branch=main&style=flat-square&label=tests"></a>
  <a href="#tested-before-release"><img alt="3,309 tests" src="https://img.shields.io/badge/tests-3%2C309%20passing-16a34a?style=flat-square"></a>
  <a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-97ca00?style=flat-square"></a>
  <a href="https://buymeacoffee.com/dinnsen"><img alt="Buy Me a Coffee" src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-support-ffdd00?style=flat-square&logo=buymeacoffee&logoColor=black"></a>
</p>

# Middagsro – meal plans and grocery shopping in Home Assistant

🇩🇰 [Læs på dansk](README.da.md)

**Middagsro** (Danish for *dinner calm*) plans the week's dinners from **real recipes and the shop's offers**,
picks the right products in the right amounts, checks the family's allergies and sends the shopping list
to the shop – chosen by the AI you have in Home Assistant, or by your own rules without one. It also shows
the recipes in the kitchen and keeps track of the food budget and what you have at home.
Choose REMA 1000, Bilka, Nemlig.com or one of 14 chains; REMA's shopping list and the BilkaToGo cart connect
directly, other shops use a list in Home Assistant.

> [!NOTE]
> Unofficial integration, not made by or affiliated with REMA 1000 or the other chains it shows offers from. REMA 1000 has no public API, so the integration uses the same calls as rema1000.dk and the web shop. It may stop working if REMA changes its site. For personal use in Denmark. The panel and the meal plans are in Danish.

## Contents

<table>
<tr>
<td valign="top" width="50%">

- [At a glance](#at-a-glance)
  - [New in 3.3 (beta)](#new-in-33-beta)
- [Tested before release](#tested-before-release)
- [Requirements](#requirements)
- [Installation](#installation)
  - [With HACS (recommended)](#with-hacs-recommended)
  - [Manually](#manually)
  - [Updating from the REMA 1000 integration (before 1.1.0)](#updating-from-the-rema-1000-integration-before-110)
- [REMA 1000's bot check: the Middagsro login app](#rema-1000s-bot-check-the-middagsro-login-app)
- [Setup](#setup)
  - [Bilka with the BilkaToGo cart](#bilka-with-the-bilkatogo-cart)
- [Settings in the panel](#settings-in-the-panel)
- [Entities](#entities)
- [Actions](#actions)
- [Examples](#examples)
- [How it works](#how-it-works)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Removing the integration](#removing-the-integration)
- [Privacy](#privacy)
- [Support](#support)
- [Licence](#licence)

</td>
<td valign="top" width="50%">

**[Features](#features)**
- [Switch between shops](#switch-between-shops)
- [The week's meal plan – real recipes, chosen with AI](#the-weeks-meal-plan--real-recipes-chosen-with-ai)
- [Recipes for the kitchen](#recipes-for-the-kitchen)
- [Allergies](#allergies)
- [The cheapest shopping list – straight into the REMA app](#the-cheapest-shopping-list--straight-into-the-rema-app)
- [Your favourite products on offer](#your-favourite-products-on-offer)
- [Food budget (*Økonomi*)](#food-budget-økonomi)
- [Receipts (*Kvitteringer*)](#receipts-kvitteringer)
- [History](#history)
- [The family's favourite dishes and dishes you don't like](#the-familys-favourite-dishes-and-dishes-you-dont-like)
- [Recipe collection – 👍, 👎 and ❤️](#recipe-collection----and-)
- [Monthly freezer cooking](#monthly-freezer-cooking)
- [Spisekammer (ingredient inventory)](#spisekammer-ingredient-inventory)
- [Overrask os (surprise us)](#overrask-os-surprise-us)
- [Offers from other shops](#offers-from-other-shops)
- [Share the list in eTilbudsavis (experimental)](#share-the-list-in-etilbudsavis-experimental)
- [Health (*Sundhed*)](#health-sundhed)
- [Settings in sub-pages](#settings-in-sub-pages)
- [Customize navigation](#customize-navigation)
- [Made for the kitchen and the sofa](#made-for-the-kitchen-and-the-sofa)
- [Mealie](#mealie)
- [Cards for your own dashboards](#cards-for-your-own-dashboards)
- [Light and dark mode](#light-and-dark-mode)
- [App on the home screen](#app-on-the-home-screen)

</td>
</tr>
</table>

<p align="center"><img src="docs/images/flow-en.jpg" alt="How a week is made: offers and recipes, the AI picks dishes, Middagsro checks the rules, products and amounts, the list is sent" width="100%"></p>

## At a glance

<table>
<tr>
<td width="33%" valign="top"><img src="docs/images/crop-plan.png" alt="The week's dinners with time, leftovers and price" width="100%"><br><b>The week in one view</b><br>Real dishes, leftovers that say for how many evenings, and the price of the whole week.</td>
<td width="33%" valign="top"><img src="docs/images/crop-day.png" alt="A dinner opened as its recipe with Skift, Flyt, Rester and the amounts" width="100%"><br><b>Every dinner is a recipe</b><br>Tap a day: swap, move, leftovers, guests. Amounts are scaled to your household.</td>
<td width="33%" valign="top"><img src="docs/images/crop-check.png" alt="An item to check: Rigtig, Forkert vare or Har det, with other products" width="100%"><br><b>Sure means sure</b><br>A product is only chosen when name and product agree. Otherwise you get one short question.</td>
</tr>
<tr>
<td width="33%" valign="top"><img src="docs/images/crop-allergy.png" alt="Dishes that don't fit the family's allergy marked Har æg i" width="100%"><br><b>Allergies checked everywhere</b><br>Dishes, steps, notes and products. Nothing with an allergen is sent without your yes.</td>
<td width="33%" valign="top"><img src="docs/images/crop-send.png" alt="Items are on the list: send them to the REMA app now or not now" width="100%"><br><b>One send</b><br>The list goes to the shop's list and, with one more tap, to the REMA app.</td>
<td width="33%" valign="top"><img src="docs/images/crop-lists.png" alt="The REMA 1000 list with the plan's items and prices" width="100%"><br><b>Lists that follow the dinners</b><br>Change a dinner and the list follows – nothing lost, nothing bought twice.</td>
</tr>
</table>

<p align="center"><img src="docs/images/devices-en.jpg" alt="Middagsro on a desktop browser and on a phone in dark mode" width="100%"></p>

### New in 3.3 (beta)

- **Meal plans from real recipes only** – your collection, REMA's recipes, your recipe sites and Mealie. The AI picks; it no longer invents dishes, amounts or products. Works without AI too.
- **The right products in the right amounts** – a product is only chosen without a question when it really is what the recipe asks for.
- **Allergies checked from dish to package** – recipes, steps, notes, REMA's own ingredient lists, and a yes only for the very product (and shop) you saw.
- **One list that follows the dinners**, safe against lost answers, restarts, power cuts and two phones at once.
- **The family is the same in every shop**: household, allergies, wishes and rules follow, the newest change wins.

Read everything in the [changelog](CHANGELOG.md). Betas are offered by HACS when you turn on *Show beta versions* for Middagsro.

## Tested before release

<p align="center"><img src="docs/images/tested-en.jpg" alt="Tested before release: 3,309 tests, 16 attack rounds, 48 AI agent runs, about 30 hours over 4 days" width="100%"></p>

Version 3.3 was built and then attacked in rounds before the beta was released (16–19 December 2026):

| Who | What they did |
|---|---|
| **Builders** | AI agents built each part – recipes and plans, products and amounts, allergies, the lists, the screens. |
| **Attackers** | Fresh agents that had not seen the work tried to break it: 26 attacker runs in 16 rounds, each writing failing tests as proof. |
| **Fixers** | Every fault was fixed at its root, and the attacker's proof became a permanent test. The next round attacked the fixes. |
| **Gate** | The beta was released when a round found no serious fault left; the last rounds found only rare edge cases, which were fixed too. |

What was run:

- **3,309 automated tests** pass (up from 931 in 3.1.4), plus `ruff`, strict `mypy` and the hassfest/HACS checks on every change.
- **Family simulations:** 1,700+ simulated family weeks with allergies in REMA 1000, Bilka, Lidl and Nemlig, with the simulated AI answering well, wrongly, with made-up dishes, with nonsense or not at all – in the final runs, 0 products with an allergen were sent without the family's yes.
- **Meal plan judge:** 560 plans (14 households × 5 shops × 4 weeks, with and without AI) scored by an independent judge: 0 rules broken.
- **List sweeps:** 5,000+ random family runs in 4 shops, and every step tried with the shop failing once, with a power cut, and with two screens at once – 0 items lost, 0 bought twice.
- **Products and names:** 1,200+ real shop product names checked for allergens (96 % caught in the last fresh set; the rest are asked about), and fresh recipe lines checked for the right product and amount.

The tests are in [`tests/`](tests). Run them with `pytest`; the long sweeps run with `DRIFT_FULL=1 pytest tests/test_drift_sweeps.py`.
Tests can't promise that nothing is ever wrong – read the package when someone has an allergy, and [report what you find](https://github.com/Dinnsen/ha-middagsro/issues).

## Features

The integration adds a **Middagsro panel** to the sidebar. It follows your Home Assistant theme, light and dark mode, and works on a computer, tablet and phone, where the tabs sit at the bottom and you can swipe between them.

### Switch between shops

When several shops are configured, use **Vi handler i** to select the active one.
Carry the displayed plan and match its products/prices for the new shop, or start
a new plan. History is preserved and items already sent stay sent. The choice can
be remembered and reset with **Spørg mig igen**. The active shop survives restarts
and is also used by dashboard cards.

Household, allergies, pantry staples and food preferences follow. Budgets, fixed
weekly items and other shop settings stay separate. Credentials and the Bilka
pickup store are changed through **Reconfigure**. Switching does not send groceries
or invoke AI.

### The week's meal plan – real recipes, chosen with AI

<img src="docs/images/plan.jpg" alt="A week's meal plan with price, budget and the dinners" width="100%">

- **Real recipes only.** The plan is made from recipes Middagsro can read: your recipe collection, REMA 1000's own recipes, the recipe sites you have chosen and your Mealie recipes. The AI you have set up in Home Assistant (an **AI Task**, e.g. Google Gemini, OpenAI or Anthropic) chooses among them for 1–14 days, around the week's offers. It no longer writes dishes, amounts or the shopping list: the list is worked out from the recipes, in amounts for your household.
- **Works without AI.** With no AI, or when it doesn't answer, answers late or answers nonsense, the plan is made by your own rules from the same recipes and marked *Lavet uden AI*.
- **AI-written dishes only when asked for.** A dish no recipe covers is written by the AI only when the family asked for it (a wish, a fixed day, a favourite without a recipe) or when there are too few recipes for the week. It is marked *AI-opskrift* and waits for your yes before its items can be sent.
- The plan follows your rules: budget, organic, requirements for eggs and milk, things to avoid, allergies, number of vegetarian dishes, leftover days, fixed days (e.g. a rye-bread day), maximum time on weekdays and your favourite dishes.
- **The rules are checked by Middagsro, not taken on the AI's word:** no dish from the last weeks again (the main dish counts: salmon is salmon, whatever the side), nothing the family dislikes or can't have, the vegetarian count, fixed days, the weekday time limit and the budget. A dish that can't be bought safely is replaced, and a plan over the budget is made cheaper. Standing points under *Det skal AI'en huske* are checked too, where the rules can read them. Anything still not kept is said on the plan.
- **Variety:** not the same starch three days running (naan and rice both count), fish in the week when a dish fits, the same meat at most twice, and more than 70 minutes on a weekday only for a dish you asked for on that day.
- **Wishes for the plan:** write in plain Danish what you want this week – "fisk tirsdag", "fredag er vi ikke hjemme", "rester torsdag", "ingen rester", "brug fløden", "pasta højst én gang", "lav ekstra mandag", "6 gæster lørdag". Each wish is shown on the plan as kept (✓) or not (✗); what can't be read is passed to the AI as written and mentioned on the plan. The wishes are used in the next plan only – also when it is made automatically – and then removed.
- **Guests per day:** *Spiser − 4 +* on a dinner, or guests in the wishes. The amounts follow, and a day with guests is never a leftovers day.
- **Holidays:** Christmas Eve, Christmas Day and New Year's Eve are empty by default, since most families have their own dinner then, and a fixed rye-bread or leftovers day doesn't land on a holiday. Tap the day for suggestions: your own roast or cod first, if you have one, or an idea.
- **Skip days** when you are not eating at home, and choose the first day yourself.
- **One plan for the week:** the plan page shows the whole week, from the family's first weekday to the last planned day, as one plan – also when it was made in several goes (a new plan from Wednesday replaces the old one from Wednesday on, after a warning if the old one isn't sent). When next week's plan is ready, it follows under its own week heading. Days that have passed are dimmed. The calendar and the *dinner today* sensor follow the same rule. The recipes tab always opens on tonight's dish.
- **Opdater madplan** (update the plan): change the settings after the plan was made (e.g. fewer days or leftover days), and the plan can be updated instead of made from scratch: as many of its dishes as possible are kept, also what you changed while it was being updated, and only what must change is changed. Only before the shopping list is sent.
- **Your own recipes are used as they are.** When a dinner is one of your favourite dishes and the recipe collection has your recipe for it (a ❤️, or the favourite's own), the plan uses that recipe – its ingredients go on the shopping list in amounts for your household, with the products it names.
- The plan says what it was checked for ("Retterne og varerne er tjekket for nødder og æg").
- Turn on **automation** to make next week's plan when the new offers come out – and optionally send it straight to the REMA list.
- **Tap a dinner** to open it as its recipe, with **Skift** (swap), **Flyt** (move), **Rester** (leftovers) and **Mere** (no cooking, skip the day, Mealie, delete). Every change has **Fortryd** (undo) in the message that follows, instead of a confirm box, and the shopping list follows along.
- **Skift** shows three other real recipes that fit the week, each with its time, the change in price ("+45 kr.") and whether it is on offer – with or without AI. Or choose *Kun vegetar*, *Vælg i opskrifter* or *Skriv selv*.
- **Flyt** moves a dish to another day – leftovers follow, and never come before the day the food is made.
- **Choose a dish yourself** for a day of the next plan (*Vælg ret*): from the recipe collection, REMA's recipes or Mealie. The rest of the week is planned around it. A dish asked for in the wishes ("frikadeller på onsdag") is kept on that day too.
- **No leftovers on chosen weekdays**, e.g. the weekend.
- **Det skal AI'en huske** (what the AI must remember): standing points for every plan, e.g. “always fresh broccoli with salmon” – typed or dictated.
- **Nutrition targets** per dinner (kcal and the split of protein, carbs and fat), and the **Sundhed** (health) tab with nutrition, the dietary advice and labels like the Keyhole.
- Buttons that use AI are marked with ✦.

<img src="docs/images/plan-tools.jpg" alt="A dinner opened as its recipe, a dinner that no longer fits an allergy, and a product with its note" width="100%">

*Tap a dinner: the recipe with Skift, Flyt, Rester and Mere, and the amounts for your household. A dinner that no longer fits an allergy says so, with Skift ret. Tap an item on the list to change its amount, swap it or see what REMA says it contains.*

### Recipes for the kitchen

<img src="docs/images/recipe.png" alt="A recipe with ticked ingredients and a timer counting down" width="100%">

Ingredients and steps in large type, in kitchen measures ("2½ spsk", "½ dl", "310 g" rather than "37,5 ml" and "312 g"). A dish cooked for leftovers says how many evenings the amounts are for ("Mængderne er til 3 aftener: onsdag, fredag og lørdag"). Tick them off as you go, start a **timer** on each step (it beeps and vibrates when time is up, whatever tab is open, and a chip at the top counts down – tap it to get back to the recipe), and tap **Hold skærmen tændt** (keep the screen on) while you cook. Leftover days point to the day the food was made. Not happy with a recipe? Make it again.

### Allergies

Tell Middagsro what the family can't have – the 14 allergens on the EU list, and anything else in your own words ("allergisk over for kylling"; below the field it says what Middagsro looks for). Every dish and every item on the list is checked, whatever put it there: a recipe, an offer, an earlier choice or another shop.

- **Has it:** an item that is, or (nearly) always contains, the allergen is shown with the reason and is not sent without your yes. A yes is for the very product you saw.
- **May have it:** an item that often contains it, and whose name doesn't say, is bought with the note *Læs på pakken* (read the package).
- **REMA's own ingredient list** is read for REMA products when someone in the family can't have something. The item shows it under **Ingredienser**, with the allergens in bold as REMA writes them and yours in red, and says whether the list was read.
- **Dishes:** a recipe from a site whose ingredients or steps have it is not used, and a dish that can't be bought safely is replaced when the plan is made. When an allergy is added later, the dishes on the plan that don't fit get *Skift ret* and *Vi laver den alligevel*.
- **What you choose yourself** gets a warning right where you chose it (a red message, the action's reply and a phone notification). Must-haves and items chosen before an allergy was added wait for your yes – also after *Fortryd*, a shop switch and the update from 3.1.
- **Dishes are checked as a whole:** ingredients, notes, name, steps and tip – also freezer dishes and leftovers. "Steg i smør", aioli or pesto in the steps counts, and a free-from product (e.g. coconut cream) only frees its own ingredient.
- **A yes is for the product and the dish you saw**, in the shop you saw it in. A yes from a screen that wasn't up to date is refused.

**What is not checked.** Other shops than REMA give no ingredient lists, so their items are judged by the product's name only. Lupin, honey, gelatine and "not spicy" are read from names only. *May have it* items are bought. Nothing found is no promise: products change, and a name can hide an ingredient. **Always read the package.**

### The cheapest shopping list – straight into the REMA app

<img src="docs/images/shopping.jpg" alt="The plan's shopping list with prices, an item to check with Rigtig, Forkert vare and Har det, and the shop's list under Lister" width="100%">

- **Madplan** is the week's shopping list, worked out from the recipes of the dinners, in amounts for your household. For every ingredient **the cheapest product that meets your rules** is found. A product is only chosen without a question when the name and the product agree both ways – fat percentage, organic, fresh, frozen or tinned, free-from, whole or sliced – and an offer only replaces it with the same kind. Otherwise you are asked (*✓ Rigtig*, *Forkert vare*, *Har det*). An item the shop doesn't sell goes on the list in its own words, marked *Ikke fundet hos REMA*; it is no question and doesn't stop the send. Items from the offer catalogue, organic items and weekly staples are marked. Tap an item to change how many, swap it or delete it.
- **One list that follows the dinners.** Every change – swap, delete, move, leftovers, guests, *Har det* – works the list out again. If more is needed, it comes as an extra line; if less, what was sent and not bought is taken off the shop's list. Bought and ticked items are never bought again. **Tjek hjemme** asks about what you may have at home (*Har* / *Mangler*).
- **Send til butik** puts the items on the shops' lists: where each one is cheapest, or everything in one shop, with the price of each choice. With a [food budget](#food-budget-økonomi) it says if the items take the week over. The same sheet asks **Send dem til REMA-appen nu** or *Ikke nu*, and remembers the answer, so the next send is one tap. *Sendt ✓* means it is in the shop's app; otherwise it says how many items are still missing there, with a button.
- **Nothing is bought twice.** Each item is noted before the shop is written to, so a lost answer, a restart or a power cut in the middle of a send doesn't double it. When the shop doesn't answer, the plan says so with *Prøv igen*; what the shop didn't take off its list is tried again every 20 minutes, and after a day you are told. A failed automatic send is tried again every hour. An item that has been sent can't get a new amount or product in Middagsro.
- **Lister** has one list per shop with everything you need, from the meal plans and your own items. The search field finds items in every shop, also the offers in REMA's catalogue.
- **Send varer** sends a shop's list to the shop's app (REMA 1000, BilkaToGo or Nemlig.com) or to eTilbudsavis, and moves it between them. In the REMA app, items without a safe match are added as text.
- **Handl nu** is for use in the shop: one shop at a time, large rows sorted by department, and the amount on the receipt is booked at the end.
- **Spar** shows what everything on the lists costs, what is cheaper in another shop, and what it all costs in one shop. **Tilbud** shows the week's offers in your shops.
- **Ryd** removes what is bought or everything, also where it was sent, and can be undone.
- **Two phones:** a change on one phone shows on the other at once, and tapping something that just changed there says so. Changes wait their turn, so none is lost.
- **Basisvarer i madplanen** (*Flere muligheder*) shows the basic items (salt, oil, butter …) the recipes use. Out of one? Tap **Tilføj til indkøb**, and the product is found by your settings.

<img src="docs/images/send.jpg" alt="Send to the shop, then send them to the REMA app now or not now" width="100%">

### Your favourite products on offer

<img src="docs/images/favorites.png" alt="Favourite products from the REMA app that are on offer" width="100%">

The products you have given a heart in the REMA 1000 app. Choose **Denne uge** (this week) or **Næste uge** (next week) to see which are on offer, with before and now price, and put them on the list with one tap. This week shows REMA's own prices, as in the app. Next week shows the avis's prices and text as soon as it is out, since REMA only has them from Sunday 02:00. Offers that only start on Thursday are shown with a blue *fra tor* badge until they start. Until next week's offers are out, this week's are shown. All favourites can be filtered.

Search REMA's products at the bottom of *Favoritter* to add favourites of your own, next to the hearts from the app.

<img src="docs/images/watch.png" alt="The watch list: where watched items are on offer, in REMA and other chains" width="100%">

**Watch list (Overvågning).** Tap the 🔔 on a favourite or any product to watch it – or type something REMA doesn't sell and watch it as text. At the top of *Favoritter* you see where the watched items are on offer: in REMA (now or from next week's avis) and in the chains you have chosen, with the price and a button that puts the item in the basket or on that chain's shopping list. In **Indstillinger → Overvågning og beskeder** you can get a notification on your phone or in Home Assistant when something on the watch list comes on offer – and only then. The list is checked every 3 hours, and each offer is told once.

### Food budget (*Økonomi*)

<img src="docs/images/budget.jpg" alt="The week's food budget as a dial with what is left, booking an amount, the week's purchases and the month with a forecast" width="100%">

The household's fixed amount for food a month, with every purchase booked against it – so you see what is left of the week while you shop, and the meal plan stays within it.

- **The front page** shows what is left of the week and per day for the rest of it, a bar with a mark for an even pace, and what the week's lists still to be bought are estimated at. **Book a purchase** below it: the amount on the receipt, the shop (REMA 1000, your other chains or *Andet*) and the day. The list you sent today can be booked with one tap.
- **The amount is spread over the month's days** (5.000 kr. in October is 161 kr. a day, 1.129 kr. a week). What a week doesn't use carries on to the next weeks of the same month, and what it overspends is taken from them; a new month starts afresh on the 1st. Everything you book counts, nappies too.
- **The *Økonomi* page** (under *Mere*): the month as a chart – spent, an even pace and a **forecast** from your own pace over the last eight weeks – the **last 12 weeks** against their budget, the **year** month by month, and the purchases of the last two months (delete one with ✕).
- **The averages that matter:** per shopping day (*Snit søndag*, *Snit torsdag*), extra trips, per adult per day (children count for less), per shop, saved on offers and what was bought outside the meal plan.
- **The meal plan keeps to it:** a new plan may cost what is left of its week (lists still to be bought before it are taken off, and never below 40 % of the week's budget); a plan over it is made cheaper.
- **Told at 80 %:** optionally a notification when 80 % of the week is used – once a week, to the same place as the watch list's.
- Three sensors – *left this week*, *spent this month*, *forecast for the month* – for dashboards and automations.

<img src="docs/images/budget-year.png" alt="Averages per shopping day, the year month by month and the latest purchases" width="100%">

**Booking by itself with Apple Pay (iPhone).** For shops without digital receipts (or a card you use everywhere), a card payment can book itself. In the *Shortcuts* app, make a personal automation **Transaction** (*Transaktion*) for your Wallet card – choose the shops (REMA 1000, Netto …), or leave them open if the card is only for food – and *Run immediately*. Add Home Assistant's action **Perform action** (*Udfør handling*), choose *Register a purchase*, and write in its data field:

```json
{"amount": "Amount", "store": "Merchant"}
```

where *Amount* and *Merchant* are not typed but inserted as the shortcut's variables (*Shortcut Input → Amount* and *→ Merchant*), so they show as blue bubbles. The amount may come as the payment shows it (*600,00 kr.*). A Siri shortcut that asks for the amount works the same way, and the action answers with what is left of the week.

### Receipts (*Kvitteringer*)

Your REMA 1000 **digital receipts** in Home Assistant, read with the account you already log in with.

- A **Seneste kvittering** sensor with the newest purchase: its date is the state, with the total, the store, the number of lines and the card used as attributes.
- The action **`middagsro.get_receipts`** returns the receipts (`limit`, and `since` for a starting date) – for a dashboard, an automation or booking them against the budget.
- REMA 1000 accounts only; it never blocks or slows setup, and simply stays empty if REMA's backend is unavailable.

Receipts come from REMA's Scan Selv backend, which uses its own sign-in; Middagsro signs in there with the same e-mail and password, separately from the web shop, so nothing extra is needed from you.

### History

<img src="docs/images/history.png" alt="Earlier meal plans with price and dishes" width="100%">

Earlier meal plans with price, status and dishes. Open an old plan and send it to the REMA list again, or delete it.

### The family's favourite dishes and dishes you don't like

<img src="docs/images/family-favorites.png" alt="The family's favourite dishes with how often" width="100%">

Describe the dishes the family loves and how often they should be on the plan (every week, every 2 weeks, every month, only when the ingredients are on offer, or just for inspiration). Dishes you don't like never go on the plan.

### Recipe collection – 👍, 👎 and ❤️

<img src="docs/images/collection.jpg" alt="The recipe collection with search, sorting and thumbs up, down and heart" width="100%">

The **Opskrifter** (recipes) tab has three pages: **Ugens opskrifter** (the week's recipes) as before, **Opskriftsamling** (the recipe collection) and **REMA-opskrifter** (REMA 1000's own recipes).

- **👍, 👎 and ❤️** on every dinner in the plan and on the recipe. 👍 saves the dish in the collection as one you like, 👎 as one you don't like (it is never put on a plan again), and ❤️ as a favourite (it also gets 👍, and the heart turns red). Tap again to take it back; 👍 after 👎 changes it.
- **Search, sort and filter** the collection (name, newest, most used, quickest; all, favourites, liked, disliked).
- **Add a recipe from a link:** paste the link to a recipe page and tap **Hent opskrift**. The recipe is read from the page (most recipe sites have it as data; otherwise the AI reads the page), and you can correct it before it is saved. The link itself is not kept. Or write a recipe yourself – type an ingredient and pick one of REMA's products for it, so the shopping list gets the very item.
- **Scan a recipe from a cookbook:** *Scan fra kogebog* takes a photo of the page (or several pages); the AI reads it, and you check and correct it before it is saved. Needs an AI Task that can read images.
- **Recipes from recipe sites:** search Valdemarsro, Madens Verden, Louises madblog, DK-kogebogen and Arla under *Opskrifter → Madsider*, save a recipe in the collection, or let the meal plan find dinners there itself (*Indstillinger → Opskrifter og madsider*). It looks for the week's offers, the season, your diet and the dishes you named, leaves out what the family can't have, and reads at most six new pages per plan (two at a time, robots.txt respected). A recipe that is used is saved with a link to its page and the products that fit, and is used again without reading the page; when you choose another product for it on the shopping list, the recipe remembers. Pages are kept on your own Home Assistant for 30 days, and only addresses on the internet are opened, never one in your home network. The settings show when a site can't be read.
- **Shops without recipes of their own** (Lidl, Netto, Bilka, Nemlig.com …): the sites you chose are where the dinners come from, so they are used whether or not *i madplanen* is on, and more pages are read. On the first card, without an AI, the sites are ticked from the start. When there are too few recipes for the week, the plan says so once, names the sites and offers *Find flere opskrifter*.
- **Open a recipe** to edit the name, times, ingredients and steps, rate it, or **put it on the meal plan** on a day you choose – its items go on the shopping list.
- New plans and swap suggestions use the family's favourites and liked dishes when they fit the week's offers, and never the disliked ones.
- **REMA 1000's recipes:** search or browse REMA's own recipes – popular, newest, *Avisopskrifter* (built on this week's offers), *Aftensmad*, *Mad for børn*, *Kødfri* and more. Each card shows the time, a rough price and how many of its items are on offer. Every ingredient is linked to one of REMA's products, so the shopping list gets the very item. Save a recipe in the collection (with its photo), or put it straight on a day of the plan. In the plan, tap a dish, **Skift** and *Vælg i opskrifter* to swap it for one of REMA's.

<img src="docs/images/rema-recipes.png" alt="REMA 1000's own recipes with time, price and how many items are on offer" width="100%">

### Monthly freezer cooking

Below the controls for a new meal plan you can make a separate **freezer plan** with four or five dishes for one cooking day – with its own wishes (*Ønsker til fryserretterne*), apart from the week's. Open it and choose portions for each dish, e.g. 16. Ingredients and the combined shopping list are recalculated from the recipe's four portions, without the household percentage or fixed weekly items. Rice and pasta for the eating day are not part of the freezer shopping. Portions lock once the groceries are sent. Freezer plans are kept apart and don't change the week's plan or the calendar.

Use **Slet** in the freezer-plan overview or **Slet fryserplan** in an open plan to delete it after confirmation. Cart contents and ingredient inventory are kept.

### Spisekammer (ingredient inventory)

Open **Spisekammer** from the navigation (under **Mere** on phones unless selected
as a shortcut). Add ingredients and quantities, e.g. *hakket oksekød, 800 g*.
Inventory is shared across shops. New weekly plans and **Månedens frysermad** use
it by default, with an opt-out for each new plan.

Recipes retain full quantities. The shopping page explains what comes from inventory
and only missing amounts are purchased. Changing freezer-plan portions recalculates
shopping and planned usage without deducting stock.

At the dish or recipe, **Retten er lavet** asks which inventory ingredients were
actually used. Only checked quantities are deducted, once per dish. **Ikke nu**
changes nothing. Freezer portions lock after usage is confirmed or a cart transfer
starts.

Plans do not reserve stock. Correct ingredients used elsewhere and check quantities
before the next plan. Stock updates affect new plans. Matching is conservative:
same ingredient names and compatible units, without guessing between pieces and
grams. A recipe changed after planning requires manual stock correction for that dish.

### Overrask os (surprise us)

<img src="docs/images/new-plan.png" alt="A new meal plan: first day, wishes, days to skip, Lav ny madplan and Overrask os" width="40%" align="right">

Next to **Lav ny madplan** on the front page: a plan with dishes the family has never had – from the recipes at hand, preferably from other cuisines – still within your budget, allergies, rules and weekday time.

Above the buttons you choose the first day, write **wishes for this plan** and tick the days you are not eating at home. The plan is made for the week of the newest avis – never for a week whose prices aren't out yet.

<br clear="right">

### Offers from other shops

<img src="docs/images/chains.png" alt="Items on the list that are cheaper in the other shops, and what the whole basket costs elsewhere" width="100%">

Under **Indstillinger → Andre butikker** you can choose other chains you also shop in (Netto, Lidl, føtex, Bilka, 365discount, MENY, SuperBrugsen, Kvickly, Brugsen, SPAR, Løvbjerg, Min Købmand, ABC Lavpris).

<img src="docs/images/search.png" alt="Searching every shop for milk: REMA's prices and the other chains' offers, the cheapest per litre marked" width="100%">

- **Search every shop** at the top of Indkøb (shopping): your own shop's products and the other shops' offers, with the cheapest per kilo, litre or piece marked. Tap the plus to put it on the list under its shop, or just write something and choose the shop.
- **Tilbud** (offers) under Indkøb shows each shop's food offers, to search and put on the list. Your own shop's avis comes first.
- **Spar** (save) under Indkøb shows what is cheaper in one of them this week, and how much you save. Move one item or all of them; or tap any item and choose the shop under *Køb varen i*.
- **A plan across the shops:** turn on *Byg madplanen på tilbud fra alle de valgte butikker* under *Andre butikker*, and the AI gets every chosen chain's offers and picks the week's best across them. Items from another shop go on that shop's own list under Indkøb; the rest is bought at REMA as before.
- In **Favoritter**, the same logo shows which of your favourite products are cheaper elsewhere that week.
- The offers come from the chains' own weekly aviser on Tjek (eTilbudsavis), the same source as REMA's avis. An item only counts as cheaper when it is the same kind of item (same words, fat percentage and organic or not), compared per kilo, litre or piece.

### Share the list in eTilbudsavis (experimental)

Under **Indstillinger → eTilbudsavis** you log in with a code sent by e-mail and pick one of your lists. Share that list in the eTilbudsavis app with the rest of the family – they don't need Home Assistant.

- **Send** under Indkøb puts the items on the list, each under its shop, and offers with their price. *Alt til eTilbudsavis* sends every shop at once.
- Ticks and amounts on the other shops' items follow **both ways**. The list is read every 5 minutes and when Indkøb is opened. What the family wrote on it themselves is on the list in Middagsro too.
- An item deleted or moved in Middagsro leaves the list. What is bought, and what the family wrote on it themselves, is left alone.
- **Fjern listen** under Indstillinger → eTilbudsavis takes it out of Middagsro again. The list in eTilbudsavis is left as it is.
- eTilbudsavis has no official access to the lists, so the connection may stop working.

### Health (*Sundhed*)

<img src="docs/images/health.png" alt="Nutrition per dinner: kcal, protein, carbs, fat and fibre, per day" width="100%">

How the week's dinners add up for an adult portion: kcal, protein, carbohydrate, fat and fibre on average and per day, against the targets you set under **Indstillinger → Næring** (the AI is asked to hit them when it plans).

<img src="docs/images/health-advice.png" alt="The official Danish dietary advice: fruit and vegetables, fish, red meat and pulses from the shopping list" width="100%">

From the shopping list: fruit and vegetables, fish (and oily fish), red meat and pulses per person against the official Danish dietary advice – children count for less – and the share of the basket with the Keyhole, organic and ASC/MSC labels.

### Settings in sub-pages

The settings are split into pages – meal plan and week, food budget, the family, dishes, shopping, what the AI must remember, nutrition, other shops, watch list and notifications, Mealie and the app – each with a short summary of what is chosen.

### Customize navigation

Open **Tilpas menu** next to the desktop navigation or under **Mere** on phones.
Choose and reorder desktop pages and the four phone shortcuts independently.
All remaining pages stay reachable under **Mere**. Preferences are stored in the
current browser/app on the device. **Gendan standard**, then **Gem menu**, restores
the defaults.

### Made for the kitchen and the sofa

- **Your typing is safe:** the field you are typing in keeps its focus and keyboard when the page updates – while a plan is being made, or the partner ticks something off.
- **Up to date when you come back:** returning to the app after a while reloads the plan and the list, so an automatic plan and the other phone's ticks show up without a tap.
- **No tap is lost:** taps while something is in flight wait their turn. An item's number is saved as soon as the taps stop, the wishes are kept as a draft, and leaving the settings with unsaved changes offers *Gem*.
- **Easy to read and tap:** contrast for small text, large touch targets, keyboard focus and Escape in sheets, and less motion when the phone asks for it. Errors are in Danish.
- Swipe between tabs on a phone; the *older plan* banner warns before an old list is sent.

### Mealie

If [Mealie](https://mealie.io) is set up in Home Assistant (the official Mealie integration), the plan can work with it – switch it on under **Indstillinger → Mealie**:

- **Start from your own recipes:** the family's recipes in Mealie are among the recipes the plan chooses from, when they fit the week's offers and your rules. A dish from Mealie keeps Mealie's ingredients and steps, and the shopping list follows them. Swapping a dish suggests your own recipes too.
- **Save a recipe in Mealie:** *Gem i Mealie* on a recipe from the plan saves it in Mealie with ingredients, steps and times.
- **Mealie's calendar:** the plan's dinners go into Mealie's meal planner (as the recipe when it is in Mealie, otherwise as a note), and are updated when a dish is swapped, deleted or a day is skipped.

The integration uses the Mealie integration's address and API token, so nothing has to be entered twice.

### Cards for your own dashboards

<img src="docs/images/cards.png" alt="Middagsro's dashboard cards on a phone, light and dark: Bubble buttons for tonight, the shopping and the budget, the week, tonight, the basket and the food budget" width="100%">

Middagsro brings six cards for your own dashboards. They come with the integration – there is no resource to add and nothing to install in HACS – and are under **Add card** (search for *Middagsro*), with a visual editor. They follow Middagsro live: a new plan, a sent list or a booked purchase shows at once.

| Card | | Size |
| --- | --- | --- |
| **Week** `custom:middagsro-week-card` | The week's dinners on one line, with tonight marked and in view. | Full width |
| **Tonight** `custom:middagsro-tonight-card` | Tonight's dish with its time, servings and type, and tomorrow's. | Half width |
| **Tonight, large** `custom:middagsro-tonight-large-card` | Tonight's recipe as on the *Opskrifter* page: ingredients and steps to tick off, and the timers. | Full width |
| **Shopping** `custom:middagsro-shopping-card` | The basket (items and price), what has been sent, what is on the REMA list now, and **Send til REMA**. | Half width |
| **Budget** `custom:middagsro-budget-card` | The week's food budget: what is left, per day, the bar with the even pace, and the month. | Half width |
| **Bubble** `custom:middagsro-bubble-card` | Tonight, the shopping or the budget as one [Bubble Card](https://github.com/Clooos/Bubble-Card) button (`show: tonight`, `shopping` or `budget`): the budget fills it like a slider with the pace marked, the shopping has a *Send* button. | One row |

**Tapping a card** opens a pop-up with that page of the panel – the day's recipe, the basket or *Økonomi* – and **Åbn i Middagsro** goes to the panel. The pop-up is Home Assistant's own dialog, so it opens above everything (also from a Bubble Card pop-up) and closes with the back button or by pulling it down on a phone. `tap_action: panel` opens the panel instead, `none` does nothing.

```yaml
type: custom:middagsro-bubble-card
show: shopping          # tonight (default), shopping or budget
name: Indkøb            # optional
tap_action: popup       # popup (default), panel or none
```

The panel's pages have addresses of their own: `/middagsro/plan`, `/middagsro/recipes/<date>`, `/middagsro/shopping`, `/middagsro/budget` and so on.

**Themes.** The cards and the pop-up follow your theme without card-mod: Home Assistant's card and dialog variables; Bubble Card's `--bubble-*` variables for the Bubble card and the pop-up (so it matches your Bubble pop-ups); and [Theme Studio](https://github.com/Dinnsen/theme-studio)'s glass blur (`--theme-studio-card-backdrop-filter`, also on the panel's own cards), raised surface (`--theme-studio-soft-background-color`), chip radius (`--theme-studio-chip-radius`) and pop-up border and shadow.

<img src="docs/images/cards-theme-studio.png" alt="The Bubble cards and the week in a Theme Studio theme, light and dark" width="100%">

### Light and dark mode

<img src="docs/images/plan-dark.jpg" alt="The meal plan in dark mode" width="100%">

### App on the home screen

Open `https://<your-home-assistant>/middagsro_app/app.html` in Safari or Chrome, log in and choose **Share → Add to Home Screen**. Middagsro then opens full screen with its icon and your Home Assistant theme – also behind the notch and home bar. Pull down to refresh. The link is also under **Indstillinger** (settings) in the panel.

## Requirements

- Home Assistant **2026.1** or newer.
- A REMA 1000 account (the same login as on rema1000.dk and in the REMA 1000 app).
- Optional, for the AI to choose the dishes: an **AI Task** in Home Assistant, e.g. from Google Generative AI, OpenAI or Anthropic (**Settings → Devices & services → Add integration**). An AI that only offers a **conversation agent** – such as [LiteLLM](https://www.home-assistant.io/integrations/litellm) – works too: choose it under the panel's settings. Without AI, the meal plan is made by your rules from the same recipes, and the shopping list, search, offers and favourites work as before. Scanning a cookbook, reading a page without recipe data, and dishes no recipe covers need the AI.

## Installation

### With HACS (recommended)

[![Open your Home Assistant and add the repository to HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Dinnsen&repository=ha-middagsro&category=integration)

1. Tap the button above, or go to **HACS → ⋮ → Custom repositories** and add `https://github.com/Dinnsen/ha-middagsro` as an **Integration**.
2. Search for **Middagsro** in HACS and tap **Download**.
3. Restart Home Assistant.

### Manually

1. Download the source code of the latest version under [Releases](https://github.com/Dinnsen/ha-middagsro/releases).
2. Copy the folder `custom_components/middagsro` to `config/custom_components/` in Home Assistant.
3. Restart Home Assistant.

### Updating from the REMA 1000 integration (before 1.1.0)

From 1.1.0 the integration's id and folder are `middagsro` (before: `rema1000`). After updating in HACS and restarting Home Assistant:

1. Go to **Settings → Devices & services → Add integration** and choose **Middagsro**.
2. It finds your REMA 1000 setup – tap **Submit**. The meal plans, settings, recipe collection, device and entities are moved over; the entities keep their IDs, and you don't log in again.
3. Delete the old folder `config/custom_components/rema1000` if HACS hasn't, and restart once more.

Actions are now called `middagsro.…` (before `rema1000.…`); change them in your automations and scripts. The home-screen app's old address still works.

## REMA 1000's bot check: the Middagsro login app

Since December 2026 REMA 1000's login can ask for a check that only a browser can do. Middagsro runs inside Home Assistant, which has no browser, so a small helper does it: **Middagsro login** (a headless browser). Only REMA 1000 needs it.

Middagsro uses it only when the login without a browser is stopped, and keeps REMA's session afterwards, so a restart needs no login. If REMA asks for the check and the helper is missing, Middagsro says so under **Settings → Repairs**, and when the helper needs an update, also there. E-mail and password go to the helper for each login and are not stored there.

### Home Assistant OS (and Supervised)

1. Go to **Settings → Apps → App store → ⋮ → Repositories** and add `https://github.com/Dinnsen/ha-middagsro`.
2. Install **Middagsro login** and start it. It has no settings.

The app talks to Middagsro over Home Assistant's internal network and has no port on your network.

### Home Assistant Container

The helper is a Docker container of its own, `ghcr.io/dinnsen/middagsro-login` (amd64 and aarch64). Run it on the same machine as Home Assistant. With Docker Compose, next to Home Assistant:

```yaml
services:
  middagsro-login:
    image: ghcr.io/dinnsen/middagsro-login:latest
    container_name: middagsro-login
    restart: unless-stopped
    ports:
      - "127.0.0.1:8099:8099"
```

Or with one command:

```bash
docker run -d --name middagsro-login --restart unless-stopped -p 127.0.0.1:8099:8099 ghcr.io/dinnsen/middagsro-login:latest
```

Middagsro finds it by itself: on the same machine (`http://127.0.0.1:8099`, when Home Assistant uses `network_mode: host`) or by its name on the same Docker network (`http://middagsro-login:8099`). If it runs elsewhere, write its address in **Login helper's address (Docker)** when you log in to REMA 1000 (or under **Reconfigure → REMA 1000**).

- **Update:** `docker compose pull middagsro-login && docker compose up -d middagsro-login` (or `docker pull`, then start the container again). Containers do not update by themselves; Middagsro tells you under Repairs when it needs a newer helper.
- **Keep it on the same machine.** E-mail and password go to the helper over plain HTTP. With the port published on `127.0.0.1` only, they never leave the machine. On another machine they cross your local network unencrypted.
- **Core** (Home Assistant in a Python environment): the same container works if the machine has Docker.

## Setup

[![Open your Home Assistant and add Middagsro.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=middagsro)

1. Go to **Settings → Devices & services → Add integration** and choose **Middagsro**.
2. Choose the shop. With **REMA 1000** you log in (below) and get prices on every item, REMA's recipes and the shopping list in the REMA app. With **Bilka** you can log in to BilkaToGo and send the groceries to the cart in the app (see [below](#bilka-with-the-bilkatogo-cart)) – or not. With **another shop** (Netto, føtex, Lidl, 365discount, MENY, SuperBrugsen, Kvickly, SPAR …) there is no login: the meal plan is built on the shop's offer catalogue, only the offers have a price, and the shopping list is kept in Home Assistant (and can also go to another to-do list, e.g. Bring!). The setup lists what only works with REMA 1000. The shop can be changed later under **Reconfigure** – meal plans, recipes and settings are kept.
3. With REMA 1000: log in:

   | Field | Description |
   |---|---|
   | **E-mail** | The e-mail you log in to rema1000.dk and the REMA 1000 app with. |
   | **Password** | Your REMA 1000 password. It is stored in Home Assistant and only sent to REMA 1000. |

4. Open **Middagsro** in the sidebar. The first card asks who eats (adults, children and their ages), what the family can't have and which recipe sites to use, and then makes the first plan. Everything else is under **Indstillinger** (settings).

The integration logs in again by itself when the session expires. If you change your password, Home Assistant asks you for the new one (**Settings → Devices & services → Middagsro**). To change the e-mail or password yourself, choose **⋮ → Reconfigure** on the integration. You can add several REMA 1000 accounts. Each gets its own entities, and the actions can target a given account; the panel shows the one added first.

### Bilka with the BilkaToGo cart

Choose **Bilka**. If you log in with your Salling Group account (the one from the BilkaToGo app) and choose a Bilka store, assortment and prices follow that store, and sending the plan puts its groceries in the same cart as in the app. You choose the pickup time and order in BilkaToGo yourself. Leave the login fields empty to use Bilka without a login: Bilka ToGo's prices on every item and the shopping list in Home Assistant.

- **The store in the app:** Middagsro makes the chosen store the active pickup store in the BilkaToGo app when Home Assistant starts and before it changes the cart. If you chose another store in the app, it is switched back. A cart set to **home delivery** is never moved to pickup: then prices follow your home address. To shop elsewhere, change the store under **⋮ → Reconfigure**.
- **Login:** after the first login Middagsro keeps BilkaToGo's login token instead of your password (Nemlig.com: its login cookie). If the shop ends the session, Home Assistant asks for the password again.
- **What the basket costs elsewhere** (*Indkøb → Spar*): the same kinds and amounts as on your list, found by the same rules as the plan's items – salmon fillets against salmon fillets, organic against organic. What a shop doesn't have is listed apart with its price at your own shop. With a login, delivery, packing fees and the minimum order come from your own cart, and for Nemlig.com the cheapest free delivery time.
- Matched products go to the cart; ingredients without a sure match stay in Middagsro and are listed apart, so you can choose a product and send the rest later. The cart can't be ticked off like a shopping list.
- Transfers keep receipts and are checked in the cart, so repeated taps and retries after a timeout don't add the same item twice.
- A Bilka setup without a login can get one under **⋮ → Reconfigure → Bilka**; meal plans and recipes are kept. The connection is unofficial and may need updating if Bilka changes its webshop.

## Settings in the panel

<img src="docs/images/settings.jpg" alt="The settings, split into pages each with a short summary" width="100%">

The settings apply every time a meal plan is made and are stored per REMA 1000 account. The panel is in Danish; the Danish name of each setting is in brackets.

| Setting | What it does | Default |
|---|---|---|
| **AI for the meal plan** (*AI til madplanen*) | Which AI Task makes the plan – or a conversation agent, for an AI without AI Tasks (LiteLLM); it is asked to answer in JSON. *Home Assistants standard* uses the AI Task chosen in the AI settings. | Default |
| **Plan starts / shopping day** (*Madplanen starter / der handles ind*) | The weekday the plan starts. The offers run from Sunday. | Sunday |
| **Number of days** (*Antal dage*) | 1–14 days. | 7 |
| **Budget** | The whole shopping list in DKK. A plan over it is made cheaper, up to twice, and what is still over is said on the plan. | 500 |
| **Organic** (*Økologi*) | *Only organic*, *Prefer organic* (if at most x % dearer than the cheapest) or *Don't mind*. | Prefer, 20 % |
| **Eggs** (*Æg*) | Cage eggs, at least free-range or organic only. | Cage eggs |
| **Milk / fruit and vegetables must be organic** | Requirements that apply whatever the price. | Off |
| **Avoid** (*Undgå*) | Meat, pork, beef, fish, shellfish, animal products (vegan), spicy food – and free text. | – |
| **Allergies** (*Allergier*) | The 14 allergens on the EU list (gluten, lactose, milk protein, egg, nuts, peanuts, soy, sesame, celery, mustard, fish, crustaceans, molluscs, lupin, sulphites) – and free text. An item that (nearly) always has it is not bought without your yes; one that may have it says "Læs på pakken". Middagsro reads the product's name and, for REMA products, REMA's own ingredient list. Always read the package. | – |
| **Family** (*Familien*) | Adults and children with age and sex, so the amounts fit. | 2 adults, 2 children |
| **Vegetarian dishes** (*Vegetarretter*) | Minimum and maximum per plan. | 0–1 |
| **Leftover days** (*Restedage*) | Days with leftovers from the day before. A fixed leftovers day (e.g. Thursday) counts as one of them. | 2 |
| **Max. minutes on weekdays** | The most time a dish may take Monday–Friday. | 30 |
| **No repeats** (*Ingen gentagelse*) | Number of weeks before a dish may come back. | 3 |
| **Fixed days** (*Faste dage*) | E.g. a rye-bread day on Wednesdays. | Thursday: rye bread |
| **Wishes for the food** (*Ønsker til maden*) | Free text for the AI. | Healthy and child-friendly |
| **Recipe sites** (*Opskrifter og madsider*) | The sites searched under *Madsider*, and (*i madplanen*) whether the plan uses them beside REMA's recipes. Shops without recipes of their own always use the chosen sites. Saved as they are ticked. | None |
| **Pantry** (*Basisvarer*) | What you always have and don't buy (salt, oil, flour …). | Salt, pepper, oil etc. |
| **Fixed weekly items** (*Faste varer hver uge*) | Search REMA's range and pick a product (or write free text) that always goes on the list. Optionally, a fixed item that is already on the REMA list (not bought) is not sent again. | – |
| **Uncertain items** (*Usikre varer*) | What a send does with items Middagsro is not sure about and nobody has checked: wait for the check (an automatic send at 02:00 goes without them), send them as chosen, or leave them out. | Wait for the check |
| **We also shop late in the week** (*Vi handler også sidst på ugen*) | Some offers only start on Thursday. Off, the meal plan only uses offers that run on the shopping day. On, it may use them in dishes from that day; the shopping list is split into the shopping day and Thursday, each sent on its own. | Off |
| **Automation** (*Automatik*) | Make next week's plan when the new offers come out, and optionally send it to the REMA list. It is sent at 02:00 on the shopping day (Thursday's items at 02:00 on Thursday), when REMA has the week's products and prices. | Off |
| **What the AI must remember** (*Det skal AI'en huske*) | Standing points for every plan, e.g. "always fresh broccoli with salmon". Also on the front page, typed or dictated. | – |
| **Nutrition** (*Næring*) | Targets per dinner for an adult: kcal and the split of protein, carbs and fat. | Off |
| **Other shops** (*Andre butikker*) | The chains you also shop in, for their offers, prices and shopping lists. | – |
| **eTilbudsavis** | Send the shopping list to a list that can be shared with the family. | Off |
| **Watch list and notifications** (*Overvågning og beskeder*) | Where to tell when something watched comes on offer: a phone (Companion app) or Home Assistant. The food budget's 80 % notice goes there too. | Off |
| **Mealie** | Use the family's Mealie recipes, save recipes there and fill Mealie's meal planner. | Off |
| **Food budget** (*Madbudget*) | The monthly amount for food (0 = off). With it, a plan's budget is what is left of its week, and *Budget* above isn't used. Optionally a notification at 80 % of the week. | Off |
| **The family's favourites** (*Familiens favoritter*) | Dishes with how often. | – |
| **Dishes the family doesn't like** | Never go on the plan. | – |

## Entities

Each REMA 1000 account becomes a service with these entities:

| Entity | Type | Description |
|---|---|---|
| **Shopping list** | `todo` | Your primary REMA list – the one shown in the app. Add, tick off, change amounts and delete; changes show in the app and the other way round. What you add (also via Assist) is matched with a REMA product; write `3 x mælk` for 3 pieces. If there is no safe match, it is added as text. |
| **Add to shopping list** | `text` | Write e.g. `letmælk`, `2 x rugbrød` or `tre poser chips`. The product is matched and put on the list, and the field is emptied afterwards. The attributes show what was added. |
| **Meal plan** | `sensor` | Status of the meal plan (*No plan*, *Generating*, *Ready*, *Sent to shopping list*, *Error*). Attributes: title, start and end date, price, budget, over budget and the dinner per day. |
| **Dinner today** | `sensor` | Today's dinner. Attributes: type, leftovers, servings, time, ingredients, number of steps, tip and tomorrow's dish. |
| **Shopping list total** | `sensor` (DKK) | Estimated price of what is still to be bought. Attributes: number of items and items without a price. |
| **Current offer catalogue** / **Next offer catalogue** | `sensor` (timestamp) | When the offers run until / from. Attributes: the catalogue's name, number of offers and when the integration first saw next week's catalogue. |
| **Food budget left this week** / **spent this month** / **forecast for the month** | `sensor` (DKK) | The food budget's numbers (unavailable without a monthly budget). The week's sensor has the week's start, end, available, spent, carry, planned and per day as attributes. |
| **Meal plan** | `calendar` | Each day's dinner as an event with time and ingredients. |
| **Make meal plan** | `button` | Makes a new plan with the settings from the panel. |
| **Send meal plan to shopping list** | `button` | Sends the newest plan to the REMA list. |

## Actions

| Action | Description | Fields |
|---|---|---|
| `middagsro.search_products` | Search REMA 1000's range with price, offers and organic. Returns a response. | `query` (required), `limit` (1–100, default 10), `config_entry_id` |
| `middagsro.get_offers` | All offers in the current or next catalogue. Returns a response. | `catalog` (`current` or `upcoming`), `config_entry_id` |
| `middagsro.add_items` | Add products (REMA product number or free text) to the REMA list. | `items` (required, list with `product_id` or `name` and optionally `amount`), `config_entry_id` |
| `middagsro.generate_meal_plan` | Make a meal plan in the background. | `start_date`, `send` (send the list when the plan is ready), `config_entry_id` |
| `middagsro.send_meal_plan` | Send a meal plan's shopping list to the REMA list. | `plan_id` (empty = newest), `part` (`main` = the shopping day, `late` = the Thursday items, `all`; default `main`), `config_entry_id` |
| `middagsro.register_purchase` | Book a purchase against the food budget. Returns what is left of the week and the month's forecast. | `amount` (required), `store` (a name like *REMA 1000 Valby* or *Netto*; default REMA 1000), `date` (default today), `note`, `config_entry_id` |

`config_entry_id` is only needed if you have several REMA 1000 accounts.

## Examples

**Add products from an automation:**

```yaml
action: middagsro.add_items
data:
  items:
    - product_id: 20494
      amount: 2
    - name: Opvasketabs
```

**Search for a product and use the response:**

```yaml
action: middagsro.search_products
data:
  query: letmælk
  limit: 5
response_variable: result
```

**Get a notification when next week's offers are out:**

```yaml
triggers:
  - trigger: state
    entity_id: sensor.middagsro_next_offer_catalogue  # your id for Next offer catalogue
    from: unknown
actions:
  - action: notify.mobile_app_your_phone
    data:
      message: "Next week's REMA offers are out – time for a new meal plan."
```

**Make and send the meal plan on Saturday morning:**

```yaml
triggers:
  - trigger: time
    at: "08:00:00"
conditions:
  - condition: time
    weekday: sat
actions:
  - action: middagsro.generate_meal_plan
    data:
      send: true
```

**By voice:** Say *"Add milk to the shopping list"* to Assist (or Siri via the Home Assistant app) if **Shopping list** is exposed to Assist. The item is matched with a REMA product and shows in the REMA 1000 app.

**On a dashboard:** Show **Dinner today** in a tile card, **Shopping list** in a to-do list card and the **Meal plan** calendar in a calendar card.

The entity IDs depend on the account's name and your language; find them under **Settings → Devices & services → Middagsro**. Installations from before 1.0.0 keep their `rema_1000_…` entity IDs; new ones get `middagsro_…`.

## How it works

- The **shopping list** is fetched from REMA 1000 every **2 minutes**, so changes in the app show up quickly in Home Assistant. Changes from Home Assistant are sent at once.
- The **offer catalogues** (current and next week) are fetched every **3 hours** from Tjek, which REMA 1000 uses for its offers.
- Prices for the meal plan are those of the plan's first day, so a plan for next week uses next week's prices and offers. REMA's prices for a week end before the avis does; until the week turns on Sunday, the week's prices still count.
- The **meal plan** is only made when you ask for it (or automatically when next week's offers are out, if turned on). The steps: the recipes that fit are gathered (your collection, REMA's, the sites', Mealie's), the AI chooses among them – or the rules do, without AI – the shopping list is worked out from the recipes, the products are found and priced by your rules, and the finished plan is checked; a dish that breaks a rule is replaced. The AI is asked once about products Middagsro is unsure of; its answer is a first choice for your check, never a sure one.
- Plans, settings and favourite dishes are stored in Home Assistant and included in backups.
- If the integration loses its connection to REMA 1000, the entities become unavailable and come back by themselves. If the login is no longer valid, Home Assistant asks you to log in again.

## Known limitations

- REMA 1000 uses the account's **primary** shopping list in Denmark. BilkaToGo uses the cart for the selected pickup store.
- The panel, meal plans and recipes are in Danish.
- Prices are REMA's web prices and can differ from the shop. Offers outside the catalogue (e.g. local in-store offers) are not known.
- Some ingredients have no REMA product (e.g. a cut of beef REMA doesn't sell). They go on the list in their own words, marked *Ikke fundet hos REMA*, and are not counted in the price.
- New, unusual dishes ask more questions than known recipes; answers are remembered for the exact name.
- Allergies are checked by REMA's ingredient lists and by names – see [Allergies](#allergies) for what is not checked. Always read the package before you cook.
- The integration uses non-public calls and may stop working if REMA 1000 changes its site.

## Troubleshooting

- **"Lavet uden AI"** on the plan: the AI wasn't chosen, didn't answer or answered something unusable, so the rules chose the dishes. Check that there is an AI Task in Home Assistant and that it is chosen under the panel's **Indstillinger**; if it is missing, there is also a message under **Settings → Repairs**.
- **Too few recipes** (shops without REMA's recipes, or many allergies): choose more recipe sites under **Indstillinger → Opskrifter og madsider**, save dishes in the collection, or use *Find flere opskrifter*.
- **Login does not work:** try logging in on rema1000.dk with the same e-mail and password. Use **Reconfigure** on the integration if you changed your password.
- **The list doesn't update in the app:** pull down in the REMA 1000 app to refresh. Home Assistant fetches the list every 2 minutes.
- **The panel shows an old version after an update:** reload the page (on a phone: close and open the app).
- **Debug log:** go to the integration and choose **Enable debug logging**. Repeat the error, then turn it off again to download the log. The password is never logged.
- **Diagnostics:** choose **⋮ → Download diagnostics** on the integration. E-mail, password, tokens and other personal data are removed before the file is saved.

Feel free to open an [issue](https://github.com/Dinnsen/ha-middagsro/issues) with the diagnostics file and a description. Please report security issues privately, see [SECURITY.md](SECURITY.md).

## Removing the integration

1. Go to **Settings → Devices & services → Middagsro** and choose **⋮ → Delete** for each account. The panel disappears when the last account is deleted. Your list in the REMA 1000 app is not touched.
2. Installed with HACS: open **Middagsro** in HACS and choose **⋮ → Remove**. Manually: delete the folder `config/custom_components/middagsro`.
3. Restart Home Assistant.

## Privacy

Credentials are stored in Home Assistant and used with the selected shop's login service.
For meal planning, settings, offers, favourite dishes, wishes and previous meals are
sent to the selected AI service. When Spisekammer is used, ingredient names and
quantities are included. The AI gets the names of the recipes to choose among (and,
for items Middagsro is unsure of, the item and the products found). Credentials and
email are not sent to the AI. The AI's answers behind the last 12 plans, recipe pages read from the sites (30 days) and REMA's
ingredient lists (two weeks) are kept in Home Assistant only. When
eTilbudsavis is connected, the e-mail address and login token are stored in Home
Assistant, and the items sent go to eTilbudsavis. Navigation
preferences are stored locally in the browser.

## Support

If you like Middagsro, you can [buy me a coffee](https://buymeacoffee.com/dinnsen).

## Licence

[MIT](LICENSE). The home-screen app includes [home-assistant-js-websocket](https://github.com/home-assistant/home-assistant-js-websocket) under the Apache-2.0 licence. REMA 1000 is a trademark of its owner; this project is not affiliated with REMA 1000 or the other chains. The other chains' names and logos are only used to show their offers.
