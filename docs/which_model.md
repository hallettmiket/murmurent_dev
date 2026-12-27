# Which model, where, and how to start it

Murmurent usually runs on Claude, in Claude Code. It can also use an **open
model**: one whose files anyone may download, so it can run on a computer of
your own or your lab's. There are two places to run one, and they are separate:
setting up one changes nothing about the other.

| | On your laptop | On the lab server |
|---|---|---|
| **Model** | Inkling 2 Mini | The one your server offers (Qwen, on ours) |
| **Set up, once** | `murmurent local-model setup` | `murmurent install --harness opencode --model-socket <path>` |
| **Start it** | Click **Murmurent Local Model** | Type `opencode` in your project's folder |
| **Speed** | Slow. A question took 5 to 9 minutes on an M3 Pro; an agent's task, 11 to 35 | Faster. Many tasks took 1 to 5 minutes, some over 20 |
| **Data you may use** | Standard and restricted, as your lab allows. Never protected | What the server's own rules allow. **On ours, Public data only for now** |
| **Needs** | A Mac with an Apple chip, 24 GB of memory or more (tried on 36 only), 17 GB of free disk | An account on the server, and access to its model |

**Which should you choose?** Claude, unless you have a reason not to: it is
faster and makes fewer mistakes. Choose the server for Public data when you
want an open model. Choose your laptop when the server is busy or out of
reach, or for work its rules do not allow, and only for the agents your lab has
approved.

A movie of two minutes shows both:
[Inkling on your laptop, Qwen on biodatsci](https://mikehallett.science/assets/videos/murmurent_open_models.html).

In both, what you type goes to the open model and is not sent to a company's
model. That is not yet the same as "nothing leaves the building": the program
around the model, OpenCode, can open web pages and has been seen to contact its
own website, and what it sends there has not been established. So **never use
protected data** with either.

## Inkling on your laptop

### Set it up once

You need Murmurent ([Install & setup](setup.md)). If you already have it,
[upgrade it](setup.md#upgrading-murmurent) first; the file and memory figures
here are for release 2026.12.3 or later. On a Mac you also need [Homebrew](https://brew.sh), a free
program that installs other programs. Then type one command:

```bash
murmurent local-model setup
```

It tells you what it will do and asks before it starts. It then:

1. checks that the computer has enough memory and disk;
2. installs the two programs the model needs: llama.cpp, which runs it, and
   OpenCode, the window you type in;
3. downloads Inkling 2 Mini (11.4 GB) from Hugging Face, a public site for
   models, and checks that the file is complete and unchanged;
4. starts the model once, to see that it runs;
5. makes the icon.

You do not need an account on Hugging Face or on the lab server. The download
is the long part. **If it stops, run the same command again**: it carries on
from where it was.

### Use it

Click **Murmurent Local Model**. On a Mac it is in the Applications folder
inside your home folder (`open ~/Applications` shows it; drag it to the Dock to
keep it there). On Linux it is in the applications menu.

A terminal window opens with OpenCode, Murmurent's rules and agents, and the
data guard. Type your question there. Close the window when you are done, and
the model stops and gives the memory back.

**It takes a good part of your computer while it is open**: about 15 GB of
memory, and nearly all of the graphics chip while it answers. On a Mac with
36 GB, video and a voice assistant kept working beside it. If yours stutters,
or before an important call, close the window.

To start in a project's folder instead:

```bash
murmurent local-model open ~/repos/my_project
```

To put one question to it from any other terminal or session, with the files it
should read:

```bash
murmurent routes                      # the routes you can use from here, and their names
murmurent ask --route <route> --file notes.md "What did we decide about batch effects?"
```

### What to use it for

Your lab decides which agents may use Inkling, and for which data;
`murmurent route` shows its table. The icon opens a window in which every agent
can be called, so keeping to that table is up to you.

In our graded test cases (December 2026) the oracle, your research memory,
passed. The security guard and the scribe raised false alarms, and the
blacksmith reported numbers its code never computed. Check what it tells you.
Those cases were run on a larger file of the same model (see below) and have
not been repeated on this one.

### If you set it up before release 2026.12.3

You have a larger file of the same model (17.5 GB). It still works, and after
the upgrade it needs about 22 GB of memory where it took 28. The file used now
needs about 15. On eight short questions the two did equally well, at about
the same speed; its makers report that it keeps 99% of the original's average score on
their own tests. To change over:

```bash
murmurent local-model setup --inkling
```

Close the Murmurent Local Model window first. The command asks before it
downloads, and leaves the old file for you to delete.

### If something goes wrong

| What you see | What to do |
|---|---|
| "Homebrew … was not found" | Install it from [brew.sh](https://brew.sh), open a new terminal, run the setup again |
| "the download stopped before the end" | Run the setup again; it carries on |
| "something other than the model came back" | Your network may want you to sign in: open any web page, sign in, then run the setup again |
| "… needs 12611 or later" | The program that runs the model is too old: `brew upgrade llama.cpp`, then run the setup again |
| "Make room, then run this again" | Free some disk space, then run the setup again |
| Other programs slow down while it is open | Close the window when you are not using it. If you still have the larger file, change over as above |
| The window closes and says the model stopped | Close other large programs. Look at `~/.murmurent/local_model/server.log` |
| "port 8181 …" | Another program uses that address: `murmurent local-model setup --port 8282` |
| Unsure whether it is running | `murmurent local-model status`; `murmurent local-model stop` stops one a crash left behind |

To remove it, delete the folder `~/models/inkling_2_mini` and the icon
(`murmurent launcher --local-model --remove`).

## The lab server's model

### Set it up once

On the server, with Murmurent installed there and OpenCode on your path:

```bash
murmurent install --harness opencode --model-socket <path>
```

The path is where the server offers its model; your administrator gives it to
you, with access to the model. On our server the model belongs to Faraday, the
lab's own AI service, so you join Faraday and agree to its rules first.

### Use it

```bash
cd ~/repos/my_project
opencode
```

**The server's rules come first.** Murmurent itself would let standard and
restricted work use this route, but where the server is stricter, the server's
rule is the one to follow. On ours, as of December 2026, that is Public data
only: published papers, published software and open datasets. Your own
unpublished results are not Public.

Faraday also has sessions of its own, sealed off from the network. Those do not
have Murmurent's agents; see Faraday's guide.

## More detail

- [A model on your own computer](harnesses.md#a-model-on-your-own-computer-in-one-click):
  using another model, and what the window contains.
- [OpenCode with a lab server's model](harnesses.md#opencode-with-a-lab-servers-model):
  how the connection is protected, and what was checked.
- [Asking another model one question](harnesses.md#asking-another-model-one-question):
  what is sent, and what is refused.
- [How five models compare](harnesses.md#how-five-models-compare) on the graded cases.
