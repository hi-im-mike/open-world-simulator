// Art and geography for this pack only. No simulated state or story outcomes.
const stops = {inn:[32, 36], library:[48, 41], workshop:[60, 55], pantry:[27, 72], postbox:[11, 65]};
const crossing = [51, 59];
const position = ([x, y]) => ({left:`${x}%`, top:`${y}%`});

export function millbrook(scene, meet) {
  // Static template: all variable story text is assigned through textContent.
  scene.innerHTML = `
    <img class="landscape" src="/millbrook.jpg" alt="Snowy paths cross Millbrook creek between the inn, library, workshop, pantry and post box.">
    <div class="snow" aria-hidden="true"></div>
    <span class="place inn">Pinecone Inn</span><span class="place library">Library</span>
    <span class="place workshop">Workshop</span><span class="place pantry">Pantry</span>
    <span class="place postbox">Post box</span>
    <button class="villager" data-person="tasha"><img src="/tasha.webp" alt=""><span>Tasha</span></button>
    <button class="villager" data-person="okafor"><img src="/okafor.webp" alt=""><span>Mr. Okafor</span></button>
    <button class="villager" data-person="mei"><img src="/mei.webp" alt=""><span>Mei</span></button>
    <div id="juniper"><span>Juniper</span><img src="/juniper.webp" alt="Juniper"></div>`;
  scene.querySelectorAll("[data-person]").forEach(button => {
    button.onclick = () => meet(button.dataset.person);
  });
  const sprite = scene.querySelector("#juniper");
  let last;
  return {
    subtitle: "A winter’s day with Juniper Pinecone",
    portrait(key) {
      const img = new Image();
      img.src = `/${key}.webp`;
      img.alt = "";
      return img;
    },
    draw({location, turn, places}, speed) {
      sprite.setAttribute("aria-label", `Juniper at ${places[location]}`);
      const destination = position(stops[location]);
      if (last && last.location !== location) {
        sprite.getAnimations().forEach(animation => animation.cancel());
        if (Math.abs(turn - last.turn) === 1 && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
          const route = [position(stops[last.location])];
          const south = place => ["pantry", "postbox"].includes(place);
          if (south(location) !== south(last.location)) route.push(position(crossing));
          sprite.animate([...route, destination], {duration:1100 / speed, easing:"ease-in-out"});
        }
      }
      Object.assign(sprite.style, destination);
      last = {location, turn};
    }
  };
}
