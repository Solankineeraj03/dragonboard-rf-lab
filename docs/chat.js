const form = document.querySelector("#chat");
const question = document.querySelector("#question");
const messages = document.querySelector("#messages");
const send = document.querySelector("#send");
const explain = document.querySelector("#explain");
const examples = [...document.querySelectorAll("[data-floor]")];
const live = location.hostname === "127.0.0.1";

document.querySelector("#mode").textContent = live ? "Local DragonBoard" : "Recorded demo";
document.querySelector("#welcome").textContent = live
  ? "Include frequency in GHz, input in dBm, supply in V, and the minimum output in dBm."
  : "Try either example to replay a verified on-board result.";
document.querySelector("#explain-option").hidden = !live;

function parseQuestion(text) {
  const decimal = "([+-]?(?:[0-9]+(?:\\.[0-9]*)?|\\.[0-9]+))";
  const normalized = text.replace(/[−–]/g, "-");
  const matches = (unit) => [...normalized.matchAll(new RegExp(decimal + "\\s*" + unit, "gi"))];
  const frequencies = matches("GHz\\b");
  const supplies = matches("(?:volts?|V)\\b");
  const powers = matches("dBm\\b(?:\\s+(input|output)\\b)?");
  if (frequencies.length !== 1 || supplies.length !== 1 || powers.length !== 2) {
    throw new Error("Include one frequency, one supply voltage, and two dBm values. Try an example below.");
  }
  const outputIndex = powers.findIndex((power) => power[2]?.toLowerCase() === "output");
  const inputIndex = powers.findIndex((power) => power[2]?.toLowerCase() === "input");
  const minOutputIndex = outputIndex >= 0 ? outputIndex : inputIndex === 1 ? 0 : 1;
  return {
    frequency: frequencies[0][1],
    inputPower: powers[1 - minOutputIndex][1],
    supply: supplies[0][1],
    minOutput: powers[minOutputIndex][1],
    explain: explain.checked,
  };
}

function recordedReply(query) {
  const {frequency, inputPower, supply, minOutput} = query;
  if (+frequency !== 2.45 || +inputPower !== -24 || +supply !== 1.2) {
    return "This recording covers 2.45 GHz, −24 dBm input, and 1.2 V supply. Try either example below.";
  }
  if (+minOutput === -7) {
    return "Feasible loads: 0 of 48 at or above −7 dBm output.\nNo sampled load met the output-power requirement.";
  }
  if (+minOutput !== -12) {
    return "This recording includes −12 dBm and −7 dBm minimum output. The local app can query other thresholds.";
  }
  return [
    "Selected load: 200 + j0 Ω",
    "PAE: 8.0550%  ·  Output: −8.0339 dBm  ·  Gain: 15.9661 dB",
    "Feasible loads: 13 of 48  ·  Simulation row 2004",
    "",
    "Qwen: This load was selected because it meets the output power requirement and has the highest power-added efficiency among loads that meet it.",
  ].join("\n");
}

function addMessage(text, kind) {
  const message = document.createElement("div");
  message.className = `message ${kind}`;
  const content = document.createElement("p");
  content.textContent = text;
  message.append(content);
  messages.append(message);
  messages.scrollTop = messages.scrollHeight;
  return content;
}

examples.forEach((button) => button.addEventListener("click", () => {
  question.value = `Which load gives the highest PAE at 2.45 GHz, −24 dBm input and 1.2 V, with at least ${button.dataset.floor} dBm output?`;
  form.requestSubmit();
}));

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = question.value.trim();
  if (!text || send.disabled) return;
  addMessage(text, "user");
  question.value = "";
  const reply = addMessage(live ? "Checking the board. A fresh simulation may take longer…" : "Checking the operating point…", "reply");
  send.disabled = true;
  examples.forEach((button) => { button.disabled = true; });
  try {
    const query = parseQuestion(text);
    if (!live) {
      reply.textContent = recordedReply(query);
    } else {
      const response = await fetch("/api/query", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(query),
      });
      const result = await response.json();
      reply.textContent = result.answer ?? result.error ?? "The query failed.";
    }
  } catch (error) {
    reply.textContent = error.message;
  } finally {
    send.disabled = false;
    examples.forEach((button) => { button.disabled = false; });
    messages.scrollTop = messages.scrollHeight;
  }
});
