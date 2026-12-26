// Runs inside Premiere Pro (ExtendScript, no newer JavaScript). `P` comes from premiere.py: what to import and which effects belong to which clip.
// Every step is written to P.log; premiere.py reads it. Times of keys are seconds from the beginning of a clip.
var LOG = new File(P.log);
LOG.encoding = "UTF-8";
function say(s) { LOG.open("a"); LOG.writeln(s); LOG.close(); }

var LOST = 0;
function attempt(what, f) { try { return f(); } catch (e) { LOST++; if (LOST < 40) say("POZOR " + what + ": " + e); return null; } }

// one parameter: a value, or {k: [[time, value], …]}
function put(prop, v, from) {
  if (!v || !v.k) { prop.setValue(v, false); return; }
  prop.setTimeVarying(true);
  for (var i = 0; i < v.k.length; i++) { prop.addKey(from + v.k[i][0]); prop.setValueAtKey(from + v.k[i][0], v.k[i][1], false); }
}

function effect(names) {
  for (var i = 0; i < names.length; i++) { var e = null; try { e = qe.project.getVideoEffectByName(names[i]); } catch (x) {} if (e && e.name !== "") return e; }
  return null;
}

// fx: [[match name of a part the clip already has or "", [names to look the effect up by], {parameter: value}], …]
function dress(clip, item, fx, what) {
  var from = clip.inPoint.seconds, own = /Opacity|Motion|Graphic Group/;                            // what every clip has; a new effect stands right behind them
  for (var i = 0; i < fx.length; i++) (function (match, names, values) {
    attempt(what + " " + (names[names.length - 1] || match), function () {
      var n = clip.components.numItems;
      if (names.length) { item.addVideoEffect(effect(names)); if (clip.components.numItems === n) throw "efekt se nepřidal"; }
      for (var c = 0; c < clip.components.numItems; c++) {
        var name = clip.components[c].matchName;
        if (names.length ? own.test(name) : name !== match) continue;
        for (var p in values) put(clip.components[c].properties[Number(p)], values[p], from);
        return;
      }
      throw "není tu";
    });
  })(fx[i][0], fx[i][1], fx[i][2]);
}

// the clips of a track as the other half of Premiere's scripting sees them, without the empty places between them
function items(track) {
  var out = [];
  for (var i = 0; i < track.numItems; i++) { var t = track.getItemAt(i), kind = ""; try { kind = t.type; } catch (x) {} if (String(kind) === "Clip") out.push(t); }
  return out;
}

function find(bin, name) {
  for (var i = 0; i < bin.children.numItems; i++) {
    var c = bin.children[i];
    if (c.name === name) return c;
    if (c.type === 2) { var deep = find(c, name); if (deep) return deep; }
  }
  return null;
}

function nearest(track, at) {
  var xs = items(track), best = null;
  for (var i = 0; i < xs.length; i++) if (!best || Math.abs(xs[i].start.secs - at) < Math.abs(best.start.secs - at)) best = xs[i];
  return best;
}

function shown() { app.project.openSequence(app.project.sequences[0].sequenceID); $.sleep(1000); return qe.project.getActiveSequence(); }

try {
  say("KROK 0 Zakládám projekt");
  if (!app.newProject(P.raw)) throw "projekt nejde založit";
  if (!app.project.importFiles([P.xml], true, app.project.rootItem, false) || !app.project.sequences.numSequences) throw "střih nejde načíst";
  app.enableQE();
  var q = shown(), done = 0, all = P.fx.length + P.texts.length + P.layers.length;
  if (P.sounds.length) attempt("hlasitost", function () {
    var e = qe.project.getAudioEffectByName("Hard Limiter");
    if (!e || !q.getAudioTrackAt(0).addAudioEffect(e)) throw "efekt se nepřidal, na Master patří Hard Limiter a " + P.loud + " dB";
  });
  app.project.save();
  app.project.closeDocument(0, 0);
  say("ULOZENO");                                                                                  // premiere.py sets the limiter in the file and puts it on the master
  for (var i = 0; !(new File(P.project)).exists; i++) { if (i > 600) throw "projekt se nevrátil"; $.sleep(100); }
  if (!app.openDocument(P.project, true, true, true)) throw "projekt nejde otevřít";
  q = shown();
  var root = app.project.rootItem, seq = app.project.sequences[0];
  if (P.tracks > seq.videoTracks.numTracks) q.addTracks(P.tracks - seq.videoTracks.numTracks, seq.videoTracks.numTracks, 0);
  q = qe.project.getActiveSequence();

  for (var i = 0; i < P.fast.length; i++) attempt("rychlost zvuku", function () { items(q.getAudioTrackAt(P.fast[i][0]))[P.fast[i][1]].setSpeed(P.fast[i][2], "", false, true, false); });     // it keeps its pitch
  attempt("přehrávací hlava", function () { seq.setPlayerPosition(String(seq.end)); });       // past the end there is no picture to draw again after every effect
  var cache = {};
  for (var i = 0; i < P.fx.length; i++) {
    var x = P.fx[i], t = x[0];
    if (!cache[t]) cache[t] = items(q.getVideoTrackAt(t));
    dress(seq.videoTracks[t].clips[x[1]], cache[t][x[1]], x[2], "stopa " + (t + 1) + " kus " + (x[1] + 1));
    if (++done % 10 === 0) say("KROK " + done / all + " Efekty " + done + " z " + all);
  }
  if (P.layers.length) {
    app.project.importFiles([P.layer], true, root, false);
    var sheet = find(root, "NEON CUT vrstva");
    for (var i = 0; i < P.layers.length; i++) (function (x) {
      attempt("vrstva úprav", function () {
        var track = seq.videoTracks[x[0]], at = new Time();
        at.seconds = x[1];
        sheet.setInPoint(0, 4);
        sheet.setOutPoint(x[2], 4);
        track.overwriteClip(sheet, at.ticks);
        for (var k = 0; k < track.clips.numItems; k++) if (Math.abs(track.clips[k].start.seconds - x[1]) < 0.02) dress(track.clips[k], nearest(qe.project.getActiveSequence().getVideoTrackAt(x[0]), x[1]), x[3], "vrstva úprav");
      });
      say("KROK " + (++done) / all + " Přechody a otřesy");
    })(P.layers[i]);
  }
  for (var i = 0; i < P.texts.length; i++) (function (x) {
    attempt("text", function () {
      var at = new Time();
      at.seconds = x[1];
      var clip = seq.importMGT(x[2], at.ticks, x[0], 0);
      if (!clip) throw "šablona textu se nevložila";
      dress(clip, nearest(qe.project.getActiveSequence().getVideoTrackAt(x[0]), x[1]), x[3], "text");
    });
    say("KROK " + (++done) / all + " Texty");
  })(P.texts[i]);

  q = qe.project.getActiveSequence();
  for (var i = 0; i < P.names.length; i++) attempt("jméno stopy", function () { if (i < q.numVideoTracks) q.getVideoTrackAt(i).setName(P.names[i]); });
  for (var i = 0; i < P.sounds.length; i++) attempt("jméno stopy", function () { if (i < q.numAudioTracks) q.getAudioTrackAt(i).setName(P.sounds[i]); });
  attempt("přehrávací hlava", function () { seq.setPlayerPosition("0"); });
  app.project.save();
  say("HOTOVO " + LOST);
} catch (e) { say("CHYBA " + e + (e.line ? " (řádek " + e.line + ")" : "")); try { app.project.save(); } catch (x) {} }
