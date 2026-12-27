"""Texts for engagement / wedding / anniversary (and the later gift / honeymoon / quest features).
Pure data - plain text only, no HTML tags and no raw < > & (handlers wrap it in their own markup)."""

# Short vows shown on the wedding card (picked at random per ceremony).
VOWS = [
    "I promise to share my last slice, my best jokes and every sunrise with you.",
    "I will cheer for your wins, hold your hand through the bad days, and never steal the blanket. Much.",
    "With you, every ordinary day feels like a festival.",
    "I choose you today, tomorrow, and in every quest still to come.",
    "You are my favourite person, my safest place and my loudest laugh.",
    "I promise to always save you the last diamond.",
    "Wherever the road leads, I want to walk it beside you.",
    "You make my world brighter than a royal treasury ever could.",
]

# venue key -> (scene line for the card, guests line)
VENUE_SCENES = {
    "simple": ("A quiet registry office, two witnesses and a very happy clerk.", "Guests: close friends and one emotional pigeon."),
    "garden": ("Under a flower arch in a lantern-lit garden, petals drifting in the breeze.", "Guests: family, friends and a string quartet of crickets."),
    "royal": ("In the grand hall of the Royal Palace, trumpets sounding as the doors swing open.", "Guests: nobles, knights, dragons in their best armour and half the kingdom."),
}

ENGAGE_PROPOSAL = [
    "is down on one knee with a sparkling ring",
    "hid a ring in a cake and you found it",
    "wrote your names in the sky with fireworks",
    "is holding out a ring with shaking hands",
]

ENGAGED_ACCEPT = [
    "said YES! The ring is on and everyone is crying happy tears.",
    "said yes before the question was even finished.",
    "said yes, and the whole chat is cheering.",
]

# Greeting DM sent by the anniversary loop. {years} {ordinal} {bonus} are filled in by the loop.
ANNIV_GREETINGS = [
    "Happy {ordinal} wedding anniversary!",
    "{years} year{plural} since the big day - congratulations!",
    "Another year, another reason to celebrate: happy {ordinal} anniversary!",
]


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suf = "th"
    else:
        suf = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


# ================================================================== Part B: gifts & love letters
# gift key -> reaction lines (plain text)
GIFT_REACTIONS = {
    "flowers": ["A bouquet that smells like spring.", "Fresh petals, fresher smiles.", "Wrapped in ribbon and a little bit of nervousness."],
    "chocolate": ["Sweet, smooth and gone in five minutes.", "A box of chocolates, half of it already missing.", "Dark, milk or both? Both."],
    "teddy": ["A huge, fluffy teddy bear with a tiny bow tie.", "It hugs back, which is more than most people do.", "The teddy has already been given a name."],
    "cake": ["A three-layer cake with candles and a very wobbly 'Congrats'.", "Cake! Nobody is sharing this one.", "Frosting everywhere, happiness everywhere."],
    "book": ["A new book for many cosy reading hours.", "The kind of story you can enjoy together.", "A bookmark, a good story and a little love."],
    "mug": ["A gift mug for tea, coffee or hot chocolate.", "Every sip comes with a little thought for you.", "Big enough for the biggest craving."],
    "plant": ["A potted plant to keep the good vibes growing.", "A little green gift that deserves a sunny spot.", "New leaves, fresh starts and a gift that grows."],
    "photo_frame": ["A frame waiting for your favourite memory.", "One photo can hold a whole thousand-word story.", "Put your best moment in this little frame."],
    "perfume": ["A lovely fragrance for special days.", "A scent to remember this moment.", "Packed with a little extra elegance."],
    "hoodie": ["A cosy hoodie for your favourite person.", "Soft, warm and chosen with care.", "Perfect for long calls and lazy evenings."],
    "jewellery": ["A sparkling keepsake for someone special.", "Something precious for a precious person.", "A little shine to make the day brighter."],
    "headphones": ["Headphones for music, calls and peaceful moments.", "A whole soundtrack, picked just for them.", "For all the songs they love to repeat."],
    "watch": ["A watch to mark every moment together.", "A timeless gift for a special person.", "Because every good moment is worth keeping."],
    "voucher": ["A gift voucher lets them choose exactly what they want.", "One little card, plenty of happy choices.", "No guessing: this gift is made for their wish list."],
}

LETTER_OPENERS = ["With all my heart", "Written just for you", "A little note from me", "Sealed with a kiss"]

# ================================================================== Part C: honeymoon
# destination key -> (emoji, name, [3 story chapters unlocked over the trip], finale shown when the trip ends)
HONEYMOON_DESTINATIONS = {
    "beach": ("🏝", "Coral Island",
              ["You step off the little boat onto warm white sand. The only footprints are yours.",
               "Midday: snorkelling over a reef full of glowing fish. A turtle swims beside you like it knows a secret.",
               "Sunset bonfire on the beach. Someone is playing a guitar, badly and wonderfully."],
              "You sail home sunburnt, sandy and completely in love."),
    "mountain": ("🏔", "Frostpeak Lodge",
                 ["A tiny wooden cabin, a roaring fireplace and snow falling past the window.",
                  "You climb to the viewpoint together. The whole valley glitters below you.",
                  "Hot chocolate under a sky so full of stars it hurts."],
                 "You head down the mountain holding hands, already planning the next trip."),
    "city": ("🌆", "Lantern City",
             ["Paper lanterns light every street as you arrive. The city smells of street food and music.",
              "You get lost on purpose in a night market and come back with way too many souvenirs.",
              "A rooftop dinner above the glowing skyline. The waiter pretends not to notice you staring at each other."],
             "You catch the late train home with sleepy heads on each other's shoulders."),
    "forest": ("🌲", "Whisperwood",
               ["You walk into an enchanted forest where the trees hum quietly when you pass.",
                "A hidden waterfall, a picnic blanket and a fox who steals one sandwich.",
                "Fireflies gather around your campfire as if they were invited."],
               "You leave the forest with pockets full of pinecones and a head full of memories."),
}

# couple quest tasks: (key, emoji, text, mode). mode 'both' = each partner must do it, 'either' = one of you is enough.
COUPLE_TASKS = [
    ("letter", "💌", "Send each other a /loveletter", "both"),
    ("gift", "🎁", "Send your partner a /sendgift", "either"),
    ("daily", "🎁", "Both claim your /daily reward", "both"),
    ("date", "💑", "Go on a /date together", "either"),
    ("work", "💼", "Both do some /work", "both"),
]

STREAK_LINES = ["Another day, another heart on the board.", "Together again today!", "The flame keeps burning.", "Love is a habit - and you have it."]
