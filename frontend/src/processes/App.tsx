import { Fragment, useCallback, useEffect, useState } from "react";
import MapPage from "./MapPage";
import { addressOf, baseScenarios, parseAddress, switchVariant, variantPair, type Address } from "./player";
import ScenarioPage from "./ScenarioPage";
import { SCENARIOS } from "./scenarios";
import { chooseScheme, useScheme } from "./useScheme";

/** The page: a header to pick the map or a scenario, and the view the address names. */
export default function App() {
  const scheme = useScheme();
  // The style sheet reads the scheme from the root element (main.tsx sets it before the first paint).
  useEffect(() => {
    document.documentElement.dataset.scheme = scheme;
  }, [scheme]);
  const [address, setAddress] = useState<Address>(() => parseAddress(window.location.hash, SCENARIOS));

  // The address follows what is shown; a notice stays until the next move.
  const go = useCallback((next: Address) => {
    setAddress(next);
    try {
      window.history.replaceState(null, "", addressOf(next, SCENARIOS));
    } catch {
      // A file:// page may refuse; the address is a convenience.
    }
  }, []);
  // The first address, and one typed by hand (replaceState does not fire hashchange),
  // are written back as what is shown: #/nowhere becomes #/map, a step past the end #/<id>/1.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the address is read at start and on hashchange, then written back as shown
    go(parseAddress(window.location.hash, SCENARIOS));
    const changed = () => go(parseAddress(window.location.hash, SCENARIOS));
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, [go]);

  const index = address.view === "scenario" ? address.index : -1;
  const onStep = useCallback((step: number) => go({ view: "scenario", index, step }), [go, index]);
  const current = index >= 0 ? SCENARIOS[index] : null;
  // The picker lists the scenarios, numbered as in the plan; a variant shows under its base.
  const listed = baseScenarios(SCENARIOS);
  const pair = current ? variantPair(SCENARIOS, current) : null;
  return (
    <div className="page">
      <header className="page-head">
        <h1>How WizSAT runs</h1>
        <nav aria-label="Views">
          <button type="button" className={address.view === "map" ? "is-on" : undefined} aria-pressed={address.view === "map"} onClick={() => go({ view: "map" })}>
            Map
          </button>
          <label>
            Scenario
            <select
              aria-label="Scenario"
              value={current?.id ?? ""}
              onChange={(e) => {
                const index = SCENARIOS.findIndex((s) => s.id === e.currentTarget.value);
                if (index >= 0) go({ view: "scenario", index, step: 0 });
              }}
            >
              <option value="" disabled>
                choose one
              </option>
              {listed.map((s, i) => (
                <Fragment key={s.id}>
                  <option value={s.id}>
                    {i + 1}. {s.title}
                  </option>
                  {/* While a variant is shown it has its own entry, so picking its base is a change that goes back to it. */}
                  {current && current !== s && current.variant?.of === s.id ? (
                    <option value={current.id}>
                      {i + 1}. {current.title}
                    </option>
                  ) : null}
                </Fragment>
              ))}
            </select>
          </label>
        </nav>
        {address.notice ? (
          <span className="notice" role="status">
            {address.notice}
          </span>
        ) : null}
        <button type="button" className="scheme-switch" onClick={() => chooseScheme(scheme === "dark" ? "light" : "dark")}>
          {scheme === "dark" ? "Light theme" : "Dark theme"}
        </button>
        <span className="small-note">best viewed full screen (F11)</span>
      </header>
      {address.view === "map" ? (
        <MapPage />
      ) : (
        <ScenarioPage
          key={pair?.base.id}
          scenario={SCENARIOS[address.index]}
          step={address.step}
          onStep={onStep}
          variant={
            pair?.variant
              ? { label: pair.variant.variant!.label, on: current === pair.variant, onToggle: () => go(switchVariant(SCENARIOS, current!, address.step)) }
              : undefined
          }
        />
      )}
    </div>
  );
}
