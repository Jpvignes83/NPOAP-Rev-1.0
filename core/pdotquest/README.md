# core.pdotquest — Ṗ / O−C pour NPOAP

Package léger inspiré de [PdotQuest](https://github.com/AeoN400/PdotQuest) (MIT),
réécrit pour s’intégrer à NPOAP / ExoPlanetPie.

## Rôle

À partir de **mid-times** déjà mesurés, compare :

- éphéméride **linéaire** \(T_0 + n P\)
- éphéméride **quadratique** \(T_0 + n P + \tfrac12 q n^2\) avec \(q=\mathrm{d}P/\mathrm{d}N\)

et rapporte **\(\dot{P}\)** en **ms/an**, BIC, résidus O−C.

Ce n’est **pas** un fit de courbe de lumière (voir ExoPlanetPie / batman).

## Usage

```python
from core.pdotquest import compare_ephemerides, load_midtimes_csv

times, errs, p0 = load_midtimes_csv("midtimes.csv", period0_d=1.09142)
res = compare_ephemerides(times, errs, p0)
print(res.summary())
print(res.quadratic.pdot_ms_per_yr)  # ms/an
```

Depuis les lignes ExoPlanetPie :

```python
from core.pdotquest import from_midtimes_rows, compare_ephemerides

times, errs, p0 = from_midtimes_rows(rows, period0_d=1.09142)
res = compare_ephemerides(times, errs, p0, use_mcmc=False)
```

Dans l’UI ExoPlanetPie (onglet G. TTV) : modèle **`pdot`**.

## Dépendances

- numpy, scipy (obligatoires pour le fit)
- emcee (optionnel, `use_mcmc=True`)
