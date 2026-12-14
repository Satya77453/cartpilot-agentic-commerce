/* CartPilot line icons (24px grid, 1.8px stroke, in the style of the open-source Lucide set).
   ico("cart") returns an <svg>; icoFor(subcategory) picks the icon used when a product photo can't load. */
"use strict";

const ICONS = {
  home: "M3 10.5 12 3l9 7.5M5 9.5V21h5v-6h4v6h5V9.5",
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-4.3-4.3",
  cart: "M3 4h2l2.4 11.2a2 2 0 0 0 2 1.6h7.7a2 2 0 0 0 2-1.5L21 8H6.2M10 21a1 1 0 1 0 0-2 1 1 0 0 0 0 2zM18 21a1 1 0 1 0 0-2 1 1 0 0 0 0 2z",
  bag: "M6 7h12l1 14H5L6 7zM9 7V5a3 3 0 0 1 6 0v2",
  user: "M12 12a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9zM4 21c1.2-4 4.4-6 8-6s6.8 2 8 6",
  users: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21c.8-3.6 3.6-5.5 7-5.5s6.2 1.9 7 5.5M16 3.5a4 4 0 0 1 0 7.5M18 15.6c2 .7 3.4 2.6 4 5.4",
  box: "M21 8 12 3 3 8v8l9 5 9-5V8zM3 8l9 5 9-5M12 13v8",
  truck: "M3 6h11v10H3zM14 10h4l3 3v3h-7zM7 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM17.5 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  refresh: "M20 11a8 8 0 0 0-14.3-4.9L4 8M4 4v4h4M4 13a8 8 0 0 0 14.3 4.9L20 16M20 20v-4h-4",
  shield: "M12 3 4 6v6c0 5 3.4 8.3 8 9 4.6-.7 8-4 8-9V6l-8-3z",
  shieldCheck: "M12 3 4 6v6c0 5 3.4 8.3 8 9 4.6-.7 8-4 8-9V6l-8-3zM8.5 12l2.5 2.5 4.5-5",
  plug: "M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0V8zM12 18v4",
  spark: "M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3zM19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z",
  chat: "M4 5h16v11H9l-5 4V5z",
  mic: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
  send: "M4 12 20 4l-6 16-2.5-6.5L4 12z",
  close: "M6 6l12 12M18 6 6 18",
  more: "M5 12h.01M12 12h.01M19 12h.01",
  chevronDown: "M6 9l6 6 6-6",
  chevronRight: "M9 6l6 6-6 6",
  chevronLeft: "M15 6l-6 6 6 6",
  pin: "M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21zM12 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
  bell: "M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15L6 16zM10 21h4",
  heart: "M12 20s-7.5-4.6-9-9.6C2 6.9 4.3 4 7.4 4c2 0 3.6 1.2 4.6 2.8C13 5.2 14.6 4 16.6 4 19.7 4 22 6.9 21 10.4 19.5 15.4 12 20 12 20z",
  tag: "M3 12V4h8l10 10-8 8L3 12zM7.5 8.5h.01",
  percent: "M19 5 5 19M7 9a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM17 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  flame: "M12 22c4 0 7-2.8 7-7 0-4.5-4-6.5-4-11-3 2-5 5-5 8-1-1-2-2.5-2-4-2 2-3 4.5-3 7 0 4.2 3 7 7 7z",
  trend: "M3 17l6-6 4 4 8-8M15 7h6v6",
  star: "M12 3l2.7 5.6 6.1.8-4.4 4.3 1 6.1L12 17l-5.4 2.8 1-6.1L3.2 9.4l6.1-.8L12 3z",
  compare: "M8 3v18M16 3v18M3 8h5M16 16h5M3 16h5M16 8h5",
  play: "M7 4l13 8-13 8V4z",
  pause: "M7 4h4v16H7zM13 4h4v16h-4z",
  stop: "M6 6h12v12H6z",
  step: "M5 5v14M9 5l10 7-10 7V5z",
  gauge: "M12 14l4-4M4 18a9 9 0 1 1 16 0",
  plus: "M12 5v14M5 12h14",
  minus: "M5 12h14",
  check: "M5 12.5l4.5 4.5L19 7.5",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
  edit: "M4 20h4L19 9l-4-4L4 16v4zM14 6l4 4",
  sliders: "M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0M14 4v4M8 10v4M16 16v4",
  bot: "M12 3v3M7 7h10a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3v-6a3 3 0 0 1 3-3zM9 12.5h.01M15 12.5h.01M9.5 16h5",
  wand: "M15 4V2M15 10V8M11 6h2M17 6h2M4 20 14 10M19 13l1 1M13 19l1 1",
  policy: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6",
  audit: "M4 4h16v4H4zM4 10h16v4H4zM4 16h16v4H4z",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
  grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  menu: "M4 6h16M4 12h16M4 18h16",
  logout: "M15 4h4v16h-4M10 8l-4 4 4 4M6 12h11",
  card: "M3 6h18v12H3zM3 10h18M7 15h4",
  gift: "M4 10h16v10H4zM3 7h18v3H3zM12 7v13M12 7c-1.5-3-5-3-5-1s3 1 5 1zM12 7c1.5-3 5-3 5-1s-3 1-5 1z",
  volume: "M4 9v6h4l5 4V5L8 9H4zM16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11",
  mute: "M4 9v6h4l5 4V5L8 9H4zM17 9l5 6M22 9l-5 6",
  globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3c2.5 2.5 3.8 5.5 3.8 9S14.5 18.5 12 21c-2.5-2.5-3.8-5.5-3.8-9S9.5 5.5 12 3z",
  cash: "M4.5 6h15a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2zM12 9.4a2.6 2.6 0 1 0 0 5.2 2.6 2.6 0 0 0 0-5.2zM6 9.5v.01M18 14.5v.01",
  collapse: "M9 4v5H4M15 20v-5h5M9 9 3.5 3.5M15 15l5.5 5.5",
  grip: "M8 20 20 8M14 20l6-6M4 20 20 4",
  handshake: "m11 17 2 2a1.4 1.4 0 0 0 2-2M14 14l2.5 2.5a1.4 1.4 0 0 0 2-2l-3.9-3.9a2.8 2.8 0 0 0-4 0l-.9.9a1.4 1.4 0 1 1-2-2l2.8-2.8a5 5 0 0 1 6 0l.6.4a3 3 0 0 0 2.2.5L21 3M21 14l-1 1M3 4l1.1 7.7a3 3 0 0 0 .8 1.7l4.2 4.2a1.4 1.4 0 0 0 2-2M3 4h8",
  expand: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
  return: "M9 14 4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3",
  eye: "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  cursor: "M5 3l14 7-6 1.8L11 18 5 3z",
  // product categories (used when a photo can't load)
  phone: "M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zM11 18h2",
  tablet: "M6 2h12a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zM11 18h2",
  laptop: "M5 5h14v10H5zM2 19h20l-2-4H4l-2 4z",
  watch: "M8 7h8v10H8zM9 7l1-4h4l1 4M9 17l1 4h4l1-4",
  headphones: "M4 15v-3a8 8 0 0 1 16 0v3M4 15h3v6H5a1 1 0 0 1-1-1v-5zM20 15h-3v6h2a1 1 0 0 0 1-1v-5z",
  earbuds: "M7 4a3 3 0 0 1 3 3v3a3 3 0 0 1-3 3v7M17 4a3 3 0 0 0-3 3v3a3 3 0 0 0 3 3v7",
  battery: "M3 8h15v8H3zM18 11h3v2h-3M6 11h5",
  speaker: "M6 3h12v18H6zM12 17a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM12 7h.01",
  tv: "M3 5h18v12H3zM8 21h8M12 17v4",
  camera: "M4 8h3l2-3h6l2 3h3v11H4zM12 17a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z",
  cable: "M7 3v5M11 3v5M5 8h8v4a4 4 0 0 1-8 0V8zM9 16v2a3 3 0 0 0 3 3h3a3 3 0 0 0 3-3V5",
  mouse: "M12 3a6 6 0 0 1 6 6v6a6 6 0 0 1-12 0V9a6 6 0 0 1 6-6zM12 7v4",
  chip: "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
  snow: "M12 2v20M4 7l16 10M20 7 4 17",
  fan: "M12 12c0-5 2-8 5-8s3 4-5 8zM12 12c5 0 8 2 8 5s-4 3-8-5zM12 12c0 5-2 8-5 8s-3-4 5-8zM12 12c-5 0-8-2-8-5s4-3 8 5z",
  pot: "M3 10h18M5 10v7a3 3 0 0 0 3 3h8a3 3 0 0 0 3-3v-7M9 6h6M12 6V4",
  kettle: "M6 20h11l1-9H5l1 9zM7 11c0-3 2-5 5-5s5 2 5 5M18 13h2a1 1 0 0 1 1 1v2l-3 2",
  shirt: "M8 3 3 6l2 5 3-1v11h8V10l3 1 2-5-5-3c-.5 1.5-2 2.5-4 2.5S8.5 4.5 8 3z",
  dress: "M9 3h6l-1 5 5 13H5l5-13-1-5z",
  shoe: "M3 17v-5l5-1 3-4 3 3 4 1c2 .5 3 2 3 4v2H3zM3 17h18",
  glasses: "M3 12h7v3a3 3 0 0 1-6 0zM14 12h7v3a3 3 0 0 1-6 0zM10 13h4M3 12l2-5M21 12l-2-5",
  ring: "M12 21a6 6 0 1 0 0-12 6 6 0 0 0 0 12zM9 9 7 4h10l-2 5",
  lipstick: "M9 21h6v-9H9zM10 12V7l4-4v9",
  bottle: "M10 2h4v4l2 3v13H8V9l2-3V2z",
  flower: "M12 12a3 3 0 1 0 0-.01M12 9V3M12 15v6M9 12H3M15 12h6",
  razor: "M8 3h8v5H8zM10 8v13h4V8",
  sofa: "M4 11V8a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v3M3 11h18v6H3zM5 17v3M19 17v3",
  lamp: "M8 3h8l3 8H5l3-8zM12 11v8M8 21h8",
  bed: "M3 18V7M3 13h18v5M21 18v-5a3 3 0 0 0-3-3H10v3M6 11h.01",
  pen: "M4 20l4-1 11-11-3-3L5 16l-1 4z",
  basket: "M3 9h18l-2 11H5L3 9zM8 9l4-6 4 6",
  cookie: "M12 3a9 9 0 1 0 9 9 4 4 0 0 1-4-4 4 4 0 0 1-5-5zM8 12h.01M12 16h.01M15 13h.01",
  cup: "M4 8h13v6a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5V8zM17 10h2a2 2 0 0 1 0 4h-2M8 3v2M12 3v2",
  dumbbell: "M6 6v12M18 6v12M3 9v6M21 9v6M6 12h12",
  ball: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3.5 9c5 1 12 1 17 0M3.5 15c5-1 12-1 17 0",
  paw: "M8 10a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM16 10a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM5 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM19 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM12 13c-3 0-5 3-5 5.5 0 1.5 1.5 2 2.5 1.5 1-.5 1.5-1 2.5-1s1.5.5 2.5 1 2.5 0 2.5-1.5C17 16 15 13 12 13z",
  toy: "M8 8a4 4 0 1 1 8 0v2H8zM6 10h12v4a6 6 0 0 1-12 0z",
};

const SUB_ICON = {
  smartphones: "phone", tablets: "tablet", smartwatch: "watch", phone_cases: "phone", power_bank: "battery",
  chargers: "cable", headphones: "headphones", earbuds: "earbuds", smart_speakers: "speaker", televisions: "tv",
  tv_accessories: "tv", laptop: "laptop", computer_accessories: "mouse", memory_storage: "chip", cameras: "camera",
  camera_accessories: "camera", electronic_accessories: "battery", large_appliances: "snow", home_appliances: "fan",
  kitchen_appliances: "pot", air_fryer: "pot", mixer_grinders: "kettle", kettles: "kettle", shirts: "shirt",
  dresses: "dress", ethnic_wear: "dress", sneakers: "shoe", watches: "watch", sunglasses: "glasses", handbags: "bag",
  jewellery: "ring", makeup: "lipstick", skin_care: "bottle", fragrances: "flower", grooming: "razor",
  kitchen_tools: "pot", home_decor: "lamp", furniture: "sofa", bedding: "bed", stationery: "pen", groceries: "basket",
  snacks: "cookie", beverages: "cup", protein_powder: "dumbbell", sports_equipment: "ball", fitness: "dumbbell",
  pet_supplies: "paw", toys: "toy",
  // benchmark pack
  air_fryer_b: "pot", coffee_maker: "cup", water_bottle: "bottle", cookware: "pot", knives: "pot", coffee_beans: "cup",
  green_tea: "cup", rice: "basket", detergent: "bottle", dish_soap: "bottle", sunscreen: "bottle", shampoo: "bottle",
  diapers: "toy", baby_wipes: "toy", dog_food: "paw", cat_litter: "paw", yoga_mat: "dumbbell", running_shoes: "shoe",
  rain_jacket: "shirt", backpack: "bag", portable_speaker: "speaker",
};
const DEPT_ICON = { mobiles: "phone", electronics: "headphones", appliances: "snow", fashion: "shirt", beauty: "lipstick",
  home_kitchen: "sofa", grocery: "basket", sports: "dumbbell", pet: "paw", toys: "toy", home: "lamp",
  household: "bottle", personal_care: "bottle", baby: "toy" };

function ico(name, size = 20, cls = "") {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "ico " + cls);
  const p = document.createElementNS(ns, "path");
  p.setAttribute("d", ICONS[name] || ICONS.bag);
  svg.append(p);
  return svg;
}
const icoFor = (sub, size = 28) => ico(SUB_ICON[sub] || "bag", size);
const icoDept = (dept, size = 20) => ico(DEPT_ICON[dept] || "grid", size);
/** Replace <i data-ico="name"> placeholders in static markup with icons. */
function hydrateIcons(root) {
  root.querySelectorAll("[data-ico]").forEach((el) => {
    if (el.querySelector("svg.ico")) return;
    el.prepend(ico(el.dataset.ico, Number(el.dataset.size || 20)));
  });
}
window.hydrateIcons = hydrateIcons;
window.ico = ico;
window.icoFor = icoFor;
window.icoDept = icoDept;
