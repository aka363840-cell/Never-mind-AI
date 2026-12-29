"""Extra lines for /joke /truth /dare /compliment /roast /lucky /8ball and group welcome / goodbye.
No <, > or & characters (Telegram HTML mode). Dares must not contain curly braces except {bot}.
Welcome / goodbye lines may use only {n} (name), {g} (group) and {e} (bot emoji)."""

JOKES_MORE = [
    "Why did the scarecrow win an award? He was outstanding in his field. 🌾",
    "What do you call cheese that isn't yours? Nacho cheese. 🧀",
    "Why can't you trust stairs? They're always up to something. 🪜",
    "I used to hate facial hair, but then it grew on me. 🧔",
    "Why did the math book look sad? It had too many problems. 📘",
    "What do you call a bear with no teeth? A gummy bear. 🐻",
    "Why don't eggs tell jokes? They'd crack each other up. 🥚",
    "What did the ocean say to the beach? Nothing, it just waved. 🌊",
    "Why did the cookie go to the doctor? Because it felt crumby. 🍪",
    "How does a penguin build its house? Igloos it together. 🐧",
    "Why was the computer cold? It left its Windows open. 💻",
    "What's a ghost's favourite fruit? Boo-berries. 👻",
    "I would tell you a construction joke, but I'm still working on it. 🏗",
    "Why did the bicycle fall over? It was two-tired. 🚲",
    "What do you call a sleeping dinosaur? A dino-snore. 🦕",
    "Why did the phone wear glasses? It lost all its contacts. 📱",
    "What do you call a fish wearing a bowtie? Sofishticated. 🐟",
    "Why don't scientists trust atoms? Because they make up everything. ⚛️",
    "What did one wall say to the other? I'll meet you at the corner. 🧱",
    "Why did the banana go to the doctor? It wasn't peeling well. 🍌",
    "What do you call a boomerang that doesn't come back? A stick. 🪃",
    "Why did the teacher wear sunglasses? Because her students were so bright. 😎",
    "What do you get when you cross a snowman and a vampire? Frostbite. ⛄",
    "Why did the tomato turn red? It saw the salad dressing. 🍅",
    "What did the zero say to the eight? Nice belt. 🔢",
    "Why do cows have hooves instead of feet? Because they lactose. 🐄",
    "What is a pirate's favourite subject? Arrr-t. 🏴‍☠️",
    "Why was the broom late? It over-swept. 🧹",
    "What do you call a factory that makes okay products? A satisfactory. 🏭",
    "How do you organise a space party? You planet. 🪐",
    "Why did the golfer bring two pairs of pants? In case he got a hole in one. ⛳",
    "What do elves learn in school? The elf-abet. 🧝",
    "I asked my dog what two minus two is. He said nothing. 🐶",
    "Why did the student eat his homework? The teacher said it was a piece of cake. 🍰",
    "What do you call a lazy kangaroo? Pouch potato. 🦘",
    "Why is the moon so rich? It has plenty of quarters. 🌙",
    "What did the big flower say to the little flower? Hi, bud. 🌸",
    "What's orange and sounds like a parrot? A carrot. 🥕",
    "Why did the singer bring a ladder? To reach the high notes. 🎤",
    "What kind of tea is hard to swallow? Reality. ☕",
    "Why did the light bulb fail its exam? It wasn't too bright. 💡",
    "Why was the math lecture so long? The professor kept going off on a tangent. 📐",
    "What do you call two monkeys that share an Amazon account? Prime mates. 🐒",
    "Why was the strawberry sad? Its parents were in a jam. 🍓",
    "What do you call a belt made of watches? A waist of time. ⌚",
    "Why did the Wi-Fi go to therapy? It had too many connection issues. 📶",
    "How do you make a tissue dance? Put a little boogie in it. 🕺",
    "What do you call a dog magician? A labracadabrador. 🐕",
    "Why do ducks make great detectives? They always quack the case. 🦆",
]
TRUTH_MORE = [
    "What's the most childish thing you still do?", "What's the longest you've gone without showering?", "What's a movie you pretend to have liked?",
    "Which chat member do you secretly think is the funniest?", "What's the silliest thing you've ever cried about?", "What's your most-used emoji and why?",
    "What was your worst haircut ever?", "What's a habit of yours that you know is weird?", "Who was the last person you stalked on social media?",
    "What's the most awkward message you've sent to the wrong person?", "What's the biggest lie you told as a kid?", "Which song do you secretly love but never admit?",
    "What's your most embarrassing nickname?", "If you could swap lives with someone in this chat for a day, who would it be?", "What's the weirdest food combo you actually enjoy?",
    "What's one thing you've never told your best friend?", "What's the worst gift you've ever received?", "Have you ever pretended to be asleep to avoid someone?",
    "What's your biggest pet peeve?", "What's something you're really bad at but love doing anyway?", "What was the last thing you Googled?",
    "What's your go-to excuse for being late?", "Have you ever laughed at the wrong time? What happened?", "What's the most trouble you've ever gotten into at school?",
    "What's the most ridiculous thing you've ever bought?", "Which celebrity would you like to have chai with?", "What's the first thing you'd do if you became invisible?",
    "What's the strangest thing in your phone gallery?", "What's your most unpopular opinion?", "Who in your family do you take after the most?",
    "If you had to delete all apps but three, which would you keep?", "What's the nicest thing someone has ever done for you?", "What's a superstition you secretly believe in?",
    "What's the longest you've stayed awake and why?", "What's one thing you wish you could tell your younger self?", "Have you ever sent a text and immediately regretted it?",
    "What's your biggest guilty pleasure?", "What did you want to be when you were five?", "What's the most spontaneous thing you've ever done?",
    "What's your most embarrassing autocorrect fail?", "Which subject did you hate the most in school?", "What would you do with a free day and one crore rupees?",
    "What's the bravest thing you've ever done?", "Who's your oldest friend, and what's your funniest memory with them?", "What's the last compliment you received?",
]
DARE_MORE = [
    "Type your next three messages without using the letter E ✍️", "Send a voice message saying the alphabet backwards 🔤", "Describe your day using only emojis 😎",
    "Say the name of every group member you remember in 20 seconds ⏱", "Send a selfie making your silliest face (keep it clean!) 🤪", "Talk like a news reporter for the next 5 messages 📺",
    "Recite a tongue twister three times in a voice note 🗣", "Give a compliment to the last person who spoke 💖", "Write a two-line rhyme about this group 🎵",
    "Make up a new word and use it in a sentence 🆕", "Change your profile picture to a cartoon for one hour 🎭", "Send a voice note of your best animal sound 🐮",
    "Share the last song you listened to 🎧", "Tell a joke in your funniest accent 🎤", "Reply to the next 3 messages only in rhymes 🎶",
    "Send a sticker that describes the person above you 🙌", "Narrate what you are doing right now like a sports commentator 🏟", "Say 'I love Mondays' in your most dramatic voice 🎬",
    "Send a photo of something blue near you 💙", "Write a one-line poem about your favourite food 🍛", "Do ten jumping jacks and send a thumbs up when done 🤸",
    "Speak only in questions for the next 5 minutes ❓", "Send your best dance move as a GIF or sticker 💃", "Say something nice about the bot, {bot} would love that 🦋",
    "Share a childhood photo, if you're comfortable 👶", "Write your name with your non-writing hand and send a photo ✍️", "Sing 'Happy Birthday' to the next person who chats 🎂",
    "Start your next three messages with 'Dear diary' 📔", "Tell the group your most useless talent 🎪", "Say 'abracadabra' and describe a magic trick you wish you could do 🪄",
    "Write a short story using exactly five words 📖", "Send a voice note of you laughing for 5 seconds 😂", "Rename yourself 'Chai Lover' for 30 minutes ☕",
    "Send a picture of your favourite snack 🍿", "Give someone in the group a funny superhero name 🦸", "Draw a quick doodle with your finger and send it 🎨",
]
COMPLIMENTS_MORE = [
    "You have a heart that makes people feel safe 🤍", "Your laugh could cheer up a rainy day ☔", "You make hard things look easy 💪",
    "You're the kind of friend everyone wishes they had 🌟", "Your ideas are a breath of fresh air 🌬", "You're braver than you believe 🦁",
    "You make the world a little kinder just by being in it 🌍", "Your smile is a free upgrade for everyone's day 😊", "You're the main character, and the best supporting actor too 🎬",
    "You bring out the best in everyone around you 🌻", "Your kindness is your superpower 🦸", "You're proof that good people exist 💖",
    "You have excellent taste, obviously 😌", "You're a natural at making people feel welcome 🏡", "You turn ordinary moments into memories 📸",
    "You've got the energy of a thousand sunrises 🌅", "Your creativity is seriously impressive 🎨", "You're someone's favourite notification 🔔",
    "You handle challenges with real grace 🕊", "You're a walking good-vibes machine ✨", "Your wisdom is far beyond your years 🧙",
    "You're the reason this chat is fun 🎉", "You're like a warm cup of chai on a cold day ☕", "You're a rare gem, and don't let anyone forget it 💎",
    "You make teamwork feel like magic 🪄", "Your positivity is contagious 🌈", "You are as dependable as sunrise 🌄",
    "You always know the right thing to say 💬", "Your hard work doesn't go unnoticed 🏆", "You're growing in ways that inspire others 🌱",
    "Your loyalty is rare and beautiful 🤝", "You're the plot twist everyone loves 🎭", "You're the friend who remembers the little things 💭",
    "You've got a big heart and an even bigger smile 😄", "You're a total legend in this group 👑",
]
ROASTS_MORE = [
    "You're the reason we have 'read receipts' 📱", "You make slow loading bars look fast ⏳", "You bring the same energy as a phone at 1% 🔋",
    "You're so dramatic, even Bollywood is taking notes 🎬", "Your sense of direction makes GPS cry 🗺", "You're a walking 'seen at 2:47 PM' 👀",
    "You say 'five minutes' and mean 'see you next week' ⏰", "You're like a Monday — nobody asked for you, but here you are 📅", "Your comebacks arrive three days late, like a courier 📦",
    "You could lose a staring contest with a wall 🧱", "You treat the snooze button like a personal friend 😴", "You have the confidence of a cat who just knocked something off the table 🐈",
    "Your jokes need a loading screen 🔄", "You're the human version of a buffering video 🌀", "You make 'I'm on my way' mean 'I haven't started getting ready' 🚿",
    "You're so chill that penguins feel overdressed 🐧", "You read the group chat but never reply — a true ghost 👻", "You'd forget your own birthday if the cake wasn't there 🎂",
    "Your phone storage is full and so is your fridge of leftovers 🍛", "If excuses were medals, you'd be a champion 🥇", "You're proof that the 'one last episode' lie never dies 📺",
    "You're so lazy you'd ask someone to hold the remote for you 🛋", "You have the focus of a squirrel at a nut festival 🐿", "You nap harder than most people work 💤",
    "Your plans are cancelled so often they're now a hobby 🗓", "You're the king or queen of 'I'll do it tomorrow' 👑", "Your Wi-Fi password is stronger than your resolutions 🔐",
    "You say 'I'm not hungry' and then eat everyone's fries 🍟", "You're a legend at turning a short text into a novel 📜", "You don't skip leg day — you skip the whole gym 🏋",
    "You treat charger slots like a rare treasure 🔌", "You're the main character of the 'I'm almost there' club 🚗", "You'd lose an argument with your own autocorrect 🤖",
    "You bring snacks to a diet and leave without them 🍪", "Just kidding — you're awesome and everyone knows it 💖",
]
MOODS_MORE = ["Curious 🧐", "Dreamy 🌙", "Goofy 🤡", "Focused 🎯", "Nostalgic 📻", "Adventurous 🧗", "Peaceful 🕊", "Playful 🎈", "Sassy 💅", "Thoughtful 💭",
              "Energetic 🏃", "Cosy ☕", "Mischievous 😏", "Grateful 🙏", "Bold 🔥"]
BALL_MORE = ["It is decidedly so 🌟", "You may rely on it 🤝", "As I see it, yes 👀", "Outlook good 🌈", "Reply hazy, try again 🌫",
             "Better not tell you now 🤐", "Concentrate and ask again 🧘", "Outlook not so good 📉", "My reply is no 🙅‍♂️"]

WELCOME_MORE = [
    "🌈 Look who's here! Welcome {n} to <b>{g}</b> 🎊", "🥳 {n} has entered <b>{g}</b>. The party can now begin! 🎈",
    "👋 Hello {n}! <b>{g}</b> just got a little more fun {e}", "🚀 {n} landed in <b>{g}</b>! Buckle up and enjoy the ride",
    "🍿 Welcome {n}! Grab some snacks, <b>{g}</b> is lively 😄", "🌟 A new star joined: {n}! Welcome to <b>{g}</b> ✨",
    "💫 {n}, you made it to <b>{g}</b>! We're so happy you're here 🤗", "🎁 Surprise! {n} just joined <b>{g}</b>. Say hi everyone 👋",
    "🌸 {n}, welcome to <b>{g}</b>! Don't be shy — say hello 🥰", "🎶 Cue the music — {n} has joined <b>{g}</b>! {e}",
    "☕ Pull up a chair {n}, you're in <b>{g}</b> now!", "🏆 Welcome {n}! You've just levelled up by joining <b>{g}</b> 💎",
    "😎 {n} just walked into <b>{g}</b> like a boss. Welcome!", "🪄 Poof! {n} appeared in <b>{g}</b>. Welcome, friend ✨",
    "🧡 Warm welcome to {n}! <b>{g}</b> is happier with you here", "🎉 Yay, {n} is here! Welcome to the <b>{g}</b> family 🏡",
]
GOODBYE_MORE = [
    "🌅 {n} has left <b>{g}</b>. Wishing you the best!", "😔 {n} slipped away from <b>{g}</b>. Come back soon!",
    "🍃 {n} floated off from <b>{g}</b>. Safe travels {e}", "👣 {n} walked out of <b>{g}</b>. The door's always open!",
    "💔 Aww, {n} left <b>{g}</b>. We'll keep your seat warm", "🛫 {n} took off from <b>{g}</b>. Fly high!",
    "🌙 Goodbye {n}! <b>{g}</b> won't be the same without you", "🕊 {n} has left the group. Take care out there!",
]

from . import pack2 as _p  # noqa: E402

WELCOME_MORE = _p.merge(WELCOME_MORE, _p.WELCOME)
GOODBYE_MORE = _p.merge(GOODBYE_MORE, _p.GOODBYE)

_CRAZY_WELCOME = [
    "🚨 BREAKING: {n} has entered <b>{g}</b>! Security level: ZERO. Chaos level: ∞ 🔥",
    "👽 Area 51 called, {n} escaped and landed in <b>{g}</b>. Welcome, earthling! 🛸",
    "🌪 {n} crashed into <b>{g}</b> like a tornado. Hold your chai ☕ and your secrets!",
    "🎰 JACKPOT! {n} just joined <b>{g}</b> — the group's IQ is unchanged but the vibes just went 📈",
    "🦖 RAWR! A wild {n} stomped into <b>{g}</b>. Nobody panic. Okay, everyone panic 😂",
    "💥 {n} kicked the door of <b>{g}</b> open. No refunds, no returns, only memes 🤡",
    "🧨 Boom! {n} dropped into <b>{g}</b>. The group chat is now 200% louder 🔊",
    "🕺 {n} walked in with main-character energy. <b>{g}</b>, you were not ready! 💃",
    "🍕 {n} joined <b>{g}</b>! Entry fee: one meme, two roasts and a slice of pizza 🍕",
    "🛸 Take me to your leader! — {n}, probably, upon landing in <b>{g}</b> 👾",
    "🔥 Warning: {n} is now in <b>{g}</b>. Side effects: random laughing, sleepless nights, zero productivity 😈",
    "🐒 Another monkey joined the circus! Welcome {n}, <b>{g}</b> has no ringmaster 🎪",
    "👑 Rise and shine, {n}! <b>{g}</b> has been waiting for its next legend (or its next victim) 😏",
    "🎤 *mic drop* {n} has entered <b>{g}</b>. The crowd goes wild!! 🎉🎉🎉",
    "🧟 {n} rose from the dead and joined <b>{g}</b>. Brainnnns... I mean, memes! 🧠",
    "🚀 T-minus zero: {n} launched into <b>{g}</b>. Next stop: inside jokes 🌌",
    "🐉 A dragon scroll said: '{n} will join <b>{g}</b> and ruin the peace.' Prophecy fulfilled 📜",
    "😎 {n} didn't join <b>{g}</b>, <b>{g}</b> got upgraded with {n}. Facts only 💯",
    "🥷 Ninja alert! {n} silently slid into <b>{g}</b>. Everyone say hi before they vanish 🌀",
    "🎭 Plot twist: {n} is the new member of <b>{g}</b>. Season 2 just got interesting 🍿",
    "🦄 Unicorn spotted! {n} just arrived in <b>{g}</b>. Make a wish ✨🌈",
    "🤖 Beep boop. New human detected: {n}. Loading <b>{g}</b> madness... 100% 🧠💥",
    "🏴‍☠️ Yo ho ho! {n} boarded the ship <b>{g}</b>. Hide the snacks, hide the treasure 💰",
    "🌋 Eruption! {n} blasted into <b>{g}</b> with zero warning and full swag 🌋😎",
    "🧙 Abracadabra! {n} appeared in <b>{g}</b>. Now pick: be a legend or be roasted 🔮",
    "🎈 POP! {n} burst into <b>{g}</b>. Free hugs, free memes, no free lunch 🤗",
    "👀 Everyone act normal... {n} just joined <b>{g}</b> and they are watching 👁👁",
    "💣 {n} is the plot twist <b>{g}</b> never asked for but absolutely needed 🎬",
    "⚡ Lightning struck and out stepped {n} into <b>{g}</b>. Respect the entrance! 🌩",
    "🍿 Grab the popcorn! {n} just walked into <b>{g}</b> and drama is about to start 🎬",
]
WELCOME_MORE = WELCOME_MORE + _CRAZY_WELCOME

TRUTH_MORE = _p.merge(TRUTH_MORE, _p.TRUTH)
DARE_MORE = _p.merge(DARE_MORE, _p.DARE)
JOKES_MORE = _p.merge(JOKES_MORE, _p.JOKES)
COMPLIMENTS_MORE = _p.merge(COMPLIMENTS_MORE, _p.COMPLIMENTS)
ROASTS_MORE = _p.merge(ROASTS_MORE, _p.ROASTS)
BALL_MORE = _p.merge(BALL_MORE, _p.BALL)
