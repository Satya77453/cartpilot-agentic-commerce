"use strict";

// Each local sheet contains sixteen original category illustrations.
const ART_KEYS = "headphones earbuds smartwatch smartphones laptop tablets televisions smart_speakers cameras air_fryer large_appliances kettles running_shoes sneakers backpack yoga_mat water_bottle protein_powder green_tea sunscreen diapers rain_jacket power_bank chargers computer_accessories keyboards memory_storage fragrances shirts handbags sunglasses kettlebells".split(" ");
function studioArt(p, variation) {
  const sub = p.subcategory === "bluetooth_speaker" ? "smart_speakers" : p.subcategory;
  const index = ART_KEYS.indexOf(sub);
  if (index < 0) return null;
  const n = index%16, row = Math.floor(n/4);
  const seed = variation ?? (Number((p.sku || "").slice(-3)) || 0);
  const sheet = index >= 16 ? "c" : (seed%2 ? "a" : "b");
  const y = sheet === "c" ? [0,33.33,66.67,100][row] : [2.7,37.1,68.1,100][row];
  // No photo yet: vary the illustration per product (colour, angle, framing, brand) so a shelf never shows
  // twenty identical pictures. Run `python -m cartpilot.data.fetch_images` to give each product a real photo.
  const hash=[...String(p.sku||p.name||sub)].reduce((a,c)=>(a*31+c.charCodeAt(0))>>>0,7);
  const colour=String((p.attributes||{}).color||"").toLowerCase();
  const HUE={blue:200,green:120,red:350,pink:300,purple:260,orange:25,yellow:50,teal:170};
  const filt=["black","grey","gray","silver"].includes(colour)?"grayscale(1) contrast(1.2)":
    colour==="white"?"grayscale(.85) brightness(1.08)":
    HUE[colour]!==undefined?`hue-rotate(${(HUE[colour]+hash%40)%360}deg) saturate(1.15)`:`hue-rotate(${hash%360}deg)`;
  const flip=hash%2?-1:1, zoom=(0.86+(hash%5)*0.04).toFixed(2), tilt=((hash>>3)%7)-3;
  const art = h("span", {class:"studio-art", role:"img", "aria-label":(p.name || sub) + " · illustrative image",
    style:"background-image:url(/static/studio-"+sheet+".png);background-position:"+((n%4)*100/3)+"% "+y+"%;filter:"+filt+
      ";transform:scale("+flip*zoom+","+zoom+") rotate("+tilt+"deg)"});
  return art;
}

function featureShelf(items) {
  if (!items?.length) return null;
  const root = h("section",{class:"spotlight","aria-label":"Featured finds"});
  const prompts = {headphones:"Noise cancelling headphones with 30 hours battery under ₹5,000",
    earbuds:"Wireless earbuds under ₹3,000",smartwatch:"Smartwatch with GPS and AMOLED under ₹5,000",
    running_shoes:"Waterproof running shoes in UK size 7 under ₹4,000"};
  const titles = {headphones:"Tune out the noise.",earbuds:"Sound on the move.",smartwatch:"Make every step count.",running_shoes:"Ready for the next kilometre."};
  let i=0,paused=matchMedia("(prefers-reduced-motion: reduce)").matches;
  function draw(k){
    i=(k+items.length)%items.length;
    const p=items[i], prompt=prompts[p.subcategory];
    root.dataset.scene=i;
    root.replaceChildren(
      h("div",{class:"spot-copy"},
        h("div",{class:"spot-kicker"},ico("spark",16),"PILOT PICKS",h("span",{},String(i+1).padStart(2,"0")+" / "+String(items.length).padStart(2,"0"))),
        h("h1",{},titles[p.subcategory]),
        h("button",{class:"spot-name",onclick:()=>openProduct(p.sku)},p.name,ico("chevronRight",15)),
        h("div",{class:"spot-price"},inr(p.price),h("s",{},inr(p.mrp)),h("small",{},p.rating+" ★")),
        h("div",{class:"spot-actions"},
          h("button",{class:"spot-live",title:prompt,onclick:()=>Live.instruct(prompt)},ico("eye",18),"Watch agent search"),
          h("button",{class:"spot-browse",onclick:()=>nav("#/search?sub="+p.subcategory)},"Shop collection")),
        h("small",{class:"spot-note"},"Demo catalogue · Illustrative images and simulated prices")),
      h("button",{class:"spot-visual",onclick:()=>openProduct(p.sku),"aria-label":"Open "+p.name},pimage(p)),
      h("div",{class:"spot-nav"},items.map((q,j)=>h("button",{class:j===i?"chosen":"","aria-label":"Show "+q.name,onclick:()=>draw(j)})),
        h("button",{class:"spot-pause","aria-label":paused?"Play carousel":"Pause carousel",onclick:()=>{paused=!paused;draw(i);}},paused?"▶":"Ⅱ")));
  }
  draw(0);
  const id=setInterval(()=>{
    if(!root.isConnected) return clearInterval(id);
    if(!paused&&!document.hidden&&!root.matches(":hover,:focus-within") && !S.busy) draw(i+1);
  },8500);
  return root;
}

function saveView(p) {
  if (!p?.sku) return;
  const recent = [p.sku,...local.get("recent",[]).filter(x=>x!==p.sku)].slice(0,12);
  local.set("recent",recent);
}

function discoveryShelf(){
  const root=h("section",{class:"row-block shelf discovery"});
  const choices=[["personal","For you"],["budget","Under ₹999"],["rated","4.5 ★ & up"]];
  let request=0;
  async function draw(mode){
    const ticket=++request, viewed=local.get("recent",[]);
    const body=h("div",{class:"rec-body","aria-live":"polite"},h("div",{class:"rec-loading"}));
    root.replaceChildren(h("div",{class:"shelf-head"},h("h2",{},"Picked for "+first(S.profile.name)),h("span",{class:"grow"}),
      h("div",{class:"rec-tabs"},choices.map(([value,name])=>h("button",{"aria-pressed":String(value===mode),onclick:()=>draw(value)},name))),
      viewed.length?h("button",{class:"btn link small",onclick:()=>{local.set("recent",[]);draw(mode);}},"Clear views"):null),body);
    try{
      const data=await call("/api/recommendations",{method:"POST",body:{viewed,saved:S.wish.map(p=>p.sku),mode}});
      if(ticket!==request || !root.isConnected)return;
      body.replaceChildren(data.items.length?carousel(data.items,{comparable:true}):h("p",{},"No eligible products here. Try another filter."));
    }catch(e){if(ticket===request)body.replaceChildren(h("button",{class:"btn",onclick:()=>draw(mode)},"Try recommendations again"));}
  }
  draw("personal");
  return root;
}

// Keep the verified ranking intact. Sorting affects only the visible order, never the agent's references.
function decisionBoard(block){
  const items=block.items;
  const c=block.constraints||{};
  const root=h("section",{class:"page decision-board"});
  const list=h("div",{class:"decision-list"});
  const amount = p => p.estimate?.total ?? p.price*(c.quantity||1);
  const min=Math.min(...items.map(amount)), high=Math.max(...items.map(x=>x.rating));
  const varied = key => new Set(items.map(key)).size>1;
  const fastest=Math.min(...items.map(x=>x.delivery_days??999));
  const sort=h("select",{"aria-label":"Sort verified shortlist"},["Agent order","Lowest price","Highest rating","Fastest delivery"].map(x=>h("option",{},x)));
  const facts=(p)=>{
    const a=p.attributes||{};
    return Object.entries(a).filter(([k,v])=>v!==false&&v!=null&&!Array.isArray(v)&&k!=="color").slice(0,4).map(([k,v])=>h("span",{},k.replaceAll("_"," ")+(v===true?"":" · "+v)));
  };
  function draw(){
    const rows=[...items];
    const cmp=[null,(a,b)=>amount(a)-amount(b),(a,b)=>b.rating-a.rating,(a,b)=>(a.delivery_days??999)-(b.delivery_days??999)][sort.selectedIndex];
    if(cmp) rows.sort(cmp);
    list.replaceChildren(...rows.map((p,j)=>{
      const rank=items.indexOf(p);
      const tags=block.browse?[]:[rank===0?"Agent’s pick":null,varied(amount)&&amount(p)===min?"Lowest price":null,varied(x=>x.rating)&&p.rating===high?"Highest rated":null,varied(x=>x.delivery_days)&&p.delivery_days===fastest?"Fastest arrival":null].filter(Boolean);
      const checks=p.compliance||[];
      const total=p.price*(c.quantity||1);
      const art=pimage(p);
      return h("article",{class:"decision-item",style:"--delay:"+(j*.09)+"s","data-sku":p.sku},
        h("button",{class:"decision-art",onclick:()=>openProduct(p.sku)},art,h("small",{},"#"+(rank+1))),
        h("div",{class:"decision-copy"},
          h("div",{class:"rank-flags"},tags.map(t=>h("b",{},t))),
          h("button",{class:"decision-name",onclick:()=>openProduct(p.sku)},p.name),
          h("div",{class:"decision-stars"},p.rating+" ★  ·  "+Number(p.reviews||0).toLocaleString("en-IN")+" ratings  ·  "+(p.delivery_eta?"Arrives "+fmtDate(p.delivery_eta):"Check delivery")),
          h("div",{class:"fact-strip"},facts(p)),
          checks.length?h("details",{},h("summary",{},checks.filter(x=>x.ok).length+" of "+checks.length+" checks passed"),checks.map(x=>h("div",{},(x.ok?"✓ ":"× ")+x.label+"  "+(x.detail||"")))):null),
        h("div",{class:"decision-cta"},h("strong",{},inr(amount(p))),
          p.estimate ? h("small",{},p.estimate.saving?h("s",{class:"list-cost"},inr(total)):null,(p.estimate.code?p.estimate.code+" · ":"")+(p.estimate.shipping?inr(p.estimate.shipping)+" delivery":"Free standard delivery")):null,
          c.max_price?h("small",{},inr(Math.abs(c.max_price-amount(p)))+(amount(p)>c.max_price?" over budget":" below budget")):null,
          block.browse?h("button",{class:"btn buy",onclick:()=>ask("add "+p.sku+" to my cart")},"Add to cart")
            :h("button",{class:"btn buy",onclick:()=>ask("buy "+p.sku+" "+(c.quantity||1)+" units")},"Review purchase"),
          h("button",{class:"btn",onclick:()=>openProduct(p.sku)},"View details")));
    }));
  }
  sort.onchange=draw;
  root.append(h("div",{class:"decision-head"},h("div",{},h("small",{}, "CARTPILOT   /   SHORTLIST"),
    h("h1",{},block.browse?"A look around · "+items.length+" kinds":(SUB_LABEL[c.subcategory]||"Your shortlist")+" · "+items.length+(items.length===1?" pick":" picks")),
    h("span",{},items[0].estimate?"Estimated total for "+(c.quantity||1)+" with best voucher and standard delivery":"Item prices before vouchers and delivery"),
    block.relaxed?h("p",{class:"relaxed-note"},block.relaxed):null),
    h("div",{class:"decision-tools"},sort, h("button",{class:"btn",onclick:()=>Pilot.openState?Pilot.hide():Pilot.show()},"Activity"),items.length>1?h("button",{class:"btn ai",onclick:()=>{S.compare=items.slice(0,4);Pilot.hide();openCompare();}},ico("compare",16),"Compare picks"):null)),list);
  draw();
  const market=marketPanel(c.subcategory,c.max_price,c.quantity);
  if(market)root.append(market);
  return root;
}

// What the shopper is looking at right now. Sent with every chat turn and suggestion refresh so the agent
// answers about *this* page ("which is better?" on Compare) and the chips match the screen.
function pageContext(){
  const d=document.getElementById("product-drawer");
  if(d && !d.hidden && d.dataset.sku) return {kind:"product",sku:d.dataset.sku};
  const [path,query]=(location.hash||"#/home").slice(1).split("?");
  const parts=path.split("/").filter(Boolean), q=new URLSearchParams(query||"");
  const kind=parts[0]||"home";
  if(kind==="compare") return {kind, skus:S.compare.map(p=>p.sku)};
  if(kind==="search") return {kind:q.get("sub")?"category":"search", sub:q.get("sub")||"", q:q.get("q")||"", cat:q.get("cat")||""};
  return {kind};
}
function shoppingContext(){
  const page=pageContext(), ctx={page};
  if(page.kind==="compare" && S.compare.length>=2) ctx.comparison_skus=S.compare.map(p=>p.sku);
  if(S.focus) ctx.viewing_sku=S.focus.sku;
  else if(page.kind==="product") ctx.viewing_sku=page.sku;
  return ctx;
}

function marketPanel(sub,cap,qty){
  const terms={smartphones:"smartphone",tablets:"tablet",headphones:"headphones",earbuds:"earbuds",laptop:"laptop",smartwatch:"smartwatch"};
  const term=terms[sub]||SUB_LABEL[sub];
  if(!term || !cap || qty>1) return null;
  const status=h("div",{"aria-live":"polite",class:"market-status"});
  const external={target:"_blank",rel:"noopener noreferrer sponsored"};
  const query=new URLSearchParams({k:term,rh:"p_36:-"+(cap*100)});
  const check=h("button",{class:"btn ai"},"Check Amazon.in");
  check.onclick=async()=>{
    check.disabled=true;
    status.replaceChildren(h("span",{class:"spinner"})," Checking Amazon India…");
    try {
      const r=await call("/api/market",{method:"POST",body:{sub,cap}});
      if(r.status!=="ok"){
        status.textContent=r.status==="unconfigured"?"Amazon API is not connected. Open Amazon.in to check prices directly.":"Amazon lookup unavailable. No live prices verified.";
        return;
      }
      status.replaceChildren(h("p",{}, "Amazon.in · "+new Date(r.fetched).toLocaleString("en-IN")+" · "+r.items.length+" of "+r.checked+" listings passed title and price checks. Confirm all specs, shipping and stock at Amazon."),
        ...r.items.map(p=>h("a",{...external,class:"market-item",href:p.url},p.image?h("img",{src:p.image,alt:"",onerror:e=>e.target.remove()}):null,h("span",{},p.title),h("b",{},"₹"+p.price.toLocaleString("en-IN")+" ↗"))),
        h("small",{},"As an Amazon Associate I earn from qualifying purchases. Prices and availability may change. The price shown at Amazon when you purchase applies."));
    } catch(e){status.textContent="Lookup failed. "+e.message;}
    finally{check.disabled=false;}
  };
  return h("section",{class:"market"},h("b",{},"Check another store"),
    h("p",{},"Search for “"+term+"” up to "+inr(cap)+". Only the category goes to the API. External results may differ from your other filters."),
    h("div",{class:"market-actions"},terms[sub]?check:null,h("a",{...external,class:"btn",href:"https://www.amazon.in/s?"+query},"Open Amazon.in ↗"),
      h("a",{...external,class:"btn",href:"https://www.flipkart.com/search?q="+encodeURIComponent(term+" under "+cap)},"Flipkart ↗")),status);
}

function budgetBoard(b,compact=false){
  const panel=h("section",{class:"budget-plan"+(compact?" compact":" page")});
  const sub=SUB_LABEL[b.sub]||"Your search";
  const pct=b.floor?Math.min(100,100*b.cap/b.floor):100;
  const body=h("div",{class:"budget-insight"},
    h("small",{},"CARTPILOT   /   BUDGET CHECK"),
    h("h2",{},sub+" · No match at "+inr(b.cap)),
    h("p",{},b.floor?b.count+" otherwise matching options in this store. Your cart is unchanged.":"Changing price alone didn’t produce a match. Try a different feature or delivery date."),
    b.floor?h("div",{class:"budget-chart"},h("div",{},h("span",{},"Your limit",h("b",{},inr(b.cap))),h("span",{},"Lowest item total",h("b",{},inr(b.floor)))),
      h("div",{class:"meter"},h("i",{style:"width:"+pct+"%"})),
      h("strong",{},inr(b.floor-b.cap)+" over budget · before delivery")):null);
  panel.append(body);
  const market=marketPanel(b.sub,b.cap,b.quantity);
  if(market) panel.append(market);
  if(b.floor)panel.append(h("div",{class:"market-actions"},
    h("button",{class:"btn",onclick:()=>ask("Under ₹"+b.floor)},"Change limit to "+inr(b.floor)+" and retry"),
    !compact?h("button",{class:"btn ghost",onclick:()=>Pilot.show()},"View activity"):null));
  return panel;
}

function choicePanel(b,expanded=false){
  const p=b.winner;
  return h("section",{class:"choice-panel"},h("small",{},"PICK FOR "+b.criterion.toUpperCase()),h("b",{},p.name+" · "+inr(p.price)),
    expanded?h("span",{},b.reason):null,
    h("div",{class:"market-actions"},h("button",{class:"btn sm ai",onclick:()=>openProduct(p.sku)},"See "+p.sku),
      ...["Lowest price","Fastest delivery",...(p.attributes?.battery_hours?["Battery life"]:[])].map(x=>h("button",{class:"btn sm",onclick:()=>ask("Which one is best for "+x+"?")},x))));
}
