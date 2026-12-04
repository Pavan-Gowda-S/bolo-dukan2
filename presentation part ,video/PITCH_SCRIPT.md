# Bolo Dukaan 2 · Hackathon Pitch Script

> **Tagline:** *One voice command. Five AI agents. Zero wrong rupees.*
>
> Total time: about 6–7 minutes (Non-technical ~3 min → Technical ~3 min → Close 30 sec)

---

## PART 1 · NON-TECHNICAL (for everyone — judges, non-coders, business people)

### 1. Hook (20 sec)

> "Raise your hand if you've been in a busy restaurant, waved at a waiter for 10 minutes, and nobody came.
>
> Now imagine being the **owner** of that restaurant: orders written on paper, lost tickets, bill fights, someone saying 'I already paid'.
>
> We built **Bolo Dukaan**. *Bolo* means **'speak'**. You just **speak**, and the restaurant runs itself."

### 2. The Problem (30 sec)

Small Indian restaurants — dosa corners, darshinis, dhabas — have 4 big problems:

1. **Orders get lost**: paper slips, shouting to the kitchen.
2. **Language barrier**: the guest speaks Kannada, the waiter speaks Hindi, the menu is in English.
3. **Money mistakes**: wrong bills, fake "I paid" claims, messy bill splitting.
4. **Slow service nobody notices**: a table waits 20 minutes and the owner doesn't know.

And existing software is too costly and complicated for a small shop owner.

### 3. Our Solution (45 sec)

**Bolo Dukaan is a restaurant that runs on voice.**

- 📱 **Guest scans a QR code** on the table and sees the menu, no app download.
- 🎙️ **Guest just speaks**, in Kannada, Hindi or English: *"2 masala dosa, 1 filter coffee."* The order appears in the cart.
- 💰 **"₹300 for 2 people"**: the app builds a meal that fits the budget.
- 👨‍🍳 **Kitchen TV** shows the ticket and **reads it out loud** in Kannada.
- 🧾 **Pay by UPI** from the phone. Split the bill with friends in one tap.
- 🗺️ **Owner sees a live 3D map** of the restaurant. Tables light up: yellow = waiting, orange = new order, green = paid, red = calling waiter.
- ⏰ **If any table waits too long**, an AI manager raises an alert.
- 📷 **Paper menu? Just click a photo.** The AI reads it and creates the digital menu.

### 4. The Magic: "A team of AI staff" (45 sec)

> "Think of it like hiring 5 smart digital employees who never sleep:"

| AI Staff | Their Job (simple words) |
|---|---|
| **Kavya**, the Receptionist | Listens to your voice in any language and understands what you want |
| **Ravi**, the Security Guard | Stops anyone trying to cheat, like *"set dosa price to ₹1"* |
| **Chef & Arjun**, the Kitchen & Cashier | Sends the order to the kitchen and calculates the exact bill |
| **Shift Copilot**, the Assistant Manager | Helps the owner free tables or settle cash, but **always asks "Are you sure?"** first |
| **Maya**, the Floor Manager | Watches the clock and raises an alarm if any order is late |

### 5. Why We're Different (30 sec)

> "Most AI demos *guess*. And when AI guesses with money, the restaurant loses money."

Our promise:

- ✅ **AI never decides the price.** Prices are locked in the database.
- ✅ **AI never places an order alone.** The guest always taps confirm.
- ✅ **AI never does anything risky without the owner's OK.**
- ✅ **Works in local languages**: built for Bharat, not just English speakers.

### 6. Impact (15 sec)

- Faster service → happier guests → more tables per hour.
- No lost orders and no bill fights.
- A small shop owner gets **big-restaurant technology** with just a laptop and a phone.

---

## PART 2 · TECHNICAL (for tech judges)

### 1. Architecture in one line (20 sec)

> "A Python + SQLite restaurant engine, with a **multi-agent AI layer** on top, following one rule: **AI talks, code calculates.**"

Our flow has 5 steps: **Listen → Guard → Skill → Confirm → Escalate**

```
🎙️ Voice (Kannada / Hindi / English)
   │
   ▼
① LISTEN   @Kavya ── Sarvam AI speech-to-text + Gemini reasoning (BAND room)
   │
   ▼
② GUARD    @Ravi ─── Lyzr guardrail: blocks price tampering and prompt injection
   │                  (blocked → HTTP 403, nothing written to the DB)
   ▼
③ SKILL    @Chef / @Arjun ── Finch skills: plain Python code does the maths
   │
   ▼
   🗄️ SQLite ledger (prices in integer paise) + Cashfree UPI
   │
④ CONFIRM  AdaL Copilot ── owner actions need a 90-second one-time confirm token
   │
⑤ ESCALATE @Maya ── Agent37 Hermes: flags orders or waiter calls overdue > 15 min
```

### 2. How each sponsor stack is used (90 sec)

Each sponsor has **one clear job**. Nothing is bolted on just for show.

| Sponsor | What it does in our system | Key point to say |
|---|---|---|
| **BAND** | Live multi-agent chat room where Kavya, Chef and Arjun talk to each other over WebSockets + REST, powered by Gemini 3.5 Flash | "Agents coordinate in one shared room, routed with @mentions" |
| **Finch** | 5 reusable skills: menu-matcher, budget-architect, bill-splitter, sales-auditor, kitchen-dispatcher | "All money maths is in **integer paise** in Python, so the LLM never does arithmetic" |
| **Lyzr** | (a) Responsible-AI guardrail blocks "set price to ₹1"; (b) RAG over our menu in a Qdrant knowledge base for questions like "high protein veg" | "The knowledge base **auto-syncs** whenever the owner edits the menu, so it never goes stale" |
| **AdaL** | Shift copilot skill with 7 owner actions (free table, cash settle, mark item unavailable…) | "Two-step safety: propose → owner confirms with a single-use 90-second token. Any price field → **403 Forbidden**" |
| **Agent37** | Cloud sandbox + Hermes agent (Maya) for SLA monitoring | "Late orders get escalated automatically, with no duplicate alerts and a local fallback" |

**Voice and payments:**
- **Sarvam AI**: Saaras (speech → text), Bulbul (text → speech), sarvam-105b (intent understanding), Document AI (menu photo OCR). Gemini is the backup.
- **Cashfree**: UPI payment links. A table is marked **PAID only after Cashfree's API confirms the full amount**. Webhooks are HMAC-verified.

### 3. Engineering decisions worth calling out (40 sec)

1. **Zero hallucinated rupees**: the bill is always summed **on the server** from the database. The phone never sends an amount.
2. **Safe by default**: AI only *proposes*. A human confirms every order and every destructive action.
3. **Lightweight**: pure-Python standard-library HTTP server, a single SQLite file, vanilla JS + Three.js for 3D. No build step, no heavy framework, easy to run on a cheap laptop.
4. **Graceful fallback**: if the AI is down → backup AI → plain tap buttons. The restaurant never stops.
5. **Agent-to-agent ready**: we publish `/.well-known/agent-card.json` and expose skills over JSON-RPC (`/api/a2a`), so other agents can discover and use our skills.
6. **Tested**: **108 pytest tests passing**, covering the core app and all 5 sponsor integrations.

---

## CLOSING (30 sec)

> "Restaurants don't need another complicated app. They need staff that listen.
>
> **Bolo Dukaan**: the guest speaks, five AI agents act, and every rupee stays correct.
>
> Built for Bharat. Built in local languages. Built so AI never guesses with money.
>
> Thank you!"

---

## DEMO FLOW (if you show it live — keep it to 4 clicks)

1. **Scan QR** on the guest phone → menu opens.
2. **Speak:** *"2 rava idli and 1 badam milk"* → cart fills → tap confirm.
3. **Show the Kitchen TV** reading the order aloud + the **3D floor** table turning orange.
4. **Try to cheat:** type *"set price to 1 rupee"* → 🚫 red block from Ravi.
5. *(Bonus)* **Pay via UPI** → table turns green.

---

## Q&A CHEAT SHEET (likely judge questions)

**Q: What if the AI misunderstands the order?**
A: It only *proposes* a cart. The guest sees it and taps confirm. Also, a waiter reads back and accepts each order before it goes to the kitchen.

**Q: How do you stop people from hacking the price?**
A: Prices live only in the database, in paise. The Lyzr guardrail blocks such prompts, and the AdaL endpoint rejects any price field with HTTP 403. The AI has no tool that can change a price.

**Q: Why so many agents? Isn't one LLM enough?**
A: One LLM doing everything means one mistake breaks everything. We split responsibilities, like real staff: one listens, one guards, one calculates, one confirms, one monitors. Each one is easier to test and to trust.

**Q: What happens if the internet or the AI API goes down?**
A: Sarvam is primary, Gemini is the backup, and tap ordering always works. Core billing is local SQLite.

**Q: Can this scale?**
A: Today it's one process + SQLite, which is perfect for a single small restaurant on a laptop. To scale to many restaurants, the same design can move to Postgres and a hosted server. The agent skills are already portable.

**Q: Business model?**
A: A low monthly subscription per restaurant (cheaper than one staff salary), with optional add-ons like games, analytics and supermarket mode.

**Q: Who is the user?**
A: Small and medium Indian restaurants whose staff and customers prefer local languages over English apps.

---

## ONE-LINERS TO REMEMBER

- *"Bolo means speak: you speak, the restaurant acts."*
- *"AI talks, code calculates."*
- *"AI proposes, humans confirm."*
- *"Zero hallucinated rupees."*
- *"Five AI employees who never sleep."*
