# -*- coding: utf-8 -*-
"""Modèles purs Observation de la Nuit (sans Tk) — miroir logique de gui.night_observation_tab."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, time as dt_time
from typing import Optional, Tuple

import numpy as np
import pytz
from astropy import units as u
from astropy.coordinates import AltAz, EarthLocation, SkyCoord, get_sun
from astropy.time import Time

logger = logging.getLogger(__name__)

EXO_ASTRO_SUN_ALT_DEG = -18.0


class EphemerisObject:
    """Objet avec coordonnées ICRS et éphémérides d'altitude."""

    def __init__(
        self,
        name: str,
        ra: float,
        dec: float,
        magnitude: Optional[float] = None,
        obj_type: str = "unknown",
        period: Optional[float] = None,
        exo_pl_tranmid_jd: Optional[float] = None,
        exo_pl_trandur_h: Optional[float] = None,
        exo_transitdepthcalc_pct: Optional[float] = None,
        exo_source: Optional[str] = None,
    ) -> None:
        self.name = name
        self.ra = ra
        self.dec = dec
        self.magnitude = magnitude
        self.obj_type = obj_type
        self.period = period
        self.exo_pl_tranmid_jd = exo_pl_tranmid_jd
        self.exo_pl_trandur_h = exo_pl_trandur_h
        self.exo_transitdepthcalc_pct = exo_transitdepthcalc_pct
        self.exo_source = (exo_source or "").strip().lower() or None
        self.alt_max = 0.0
        self.alt_max_time = None
        self.rise_time = None
        self.set_time = None
        self.transit_time = None

    def ra_sexagesimal(self) -> str:
        ra_hours = self.ra / 15.0
        hours = int(ra_hours)
        minutes_float = (ra_hours - hours) * 60.0
        minutes = int(minutes_float)
        seconds = (minutes_float - minutes) * 60.0
        return f"{hours:02d}:{minutes:02d}:{seconds:05.2f}"

    def dec_sexagesimal(self) -> str:
        dec_abs = abs(self.dec)
        sign = "+" if self.dec >= 0 else "-"
        degrees = int(dec_abs)
        minutes_float = (dec_abs - degrees) * 60.0
        minutes = int(minutes_float)
        seconds = (minutes_float - minutes) * 60.0
        return f"{sign}{degrees:02d}:{minutes:02d}:{seconds:05.2f}"

    def coordinates_sexagesimal(self) -> str:
        return f"RA={self.ra_sexagesimal()} DEC={self.dec_sexagesimal()}"


def parse_icrs_sexagesimal_to_deg(
    ra_h: str,
    ra_m: str,
    ra_s: str,
    dec_d: str,
    dec_m: str,
    dec_s: str,
    dec_south: bool,
) -> Optional[Tuple[float, float]]:
    """RA (h m s) + DEC (d m s) → degrés ICRS."""

    def _f(x: str) -> Optional[float]:
        t = (x or "").strip().replace(",", ".")
        if t == "":
            return None
        try:
            return float(t)
        except ValueError:
            return None

    h = _f(ra_h)
    if h is None:
        return None
    m_ra = _f(ra_m) or 0.0
    s_ra = _f(ra_s) or 0.0
    ra_hours = h + m_ra / 60.0 + s_ra / 3600.0
    if ra_hours < 0 or ra_hours >= 24.0:
        return None
    ra_deg = ra_hours * 15.0

    d0 = _f(dec_d)
    if d0 is None:
        return None
    m_dec = _f(dec_m) or 0.0
    s_dec = _f(dec_s) or 0.0
    sign = -1.0 if (dec_south or d0 < 0) else 1.0
    dec_abs = abs(d0) + m_dec / 60.0 + s_dec / 3600.0
    if dec_abs > 90.0:
        return None
    return ra_deg, sign * dec_abs


def parse_ra_dec_degrees(ra_str: str, dec_str: str) -> Optional[Tuple[float, float]]:
    """Parse RA/Dec en degrés (décimal) ou heures décimales * 15 si RA ∈ [0, 24)."""
    try:
        ra = float((ra_str or "").strip().replace(",", "."))
        dec = float((dec_str or "").strip().replace(",", "."))
    except ValueError:
        return None
    if abs(ra) <= 24.0 and abs(dec) <= 90.0 and abs(ra) < 24.0:
        # Ambigu : si |ra| < 24 on suppose heures → degrés
        ra = ra * 15.0
    if not (-90.0 <= dec <= 90.0) or not (0.0 <= ra < 360.0):
        return None
    return ra, dec


class NightEphemerides:
    """Calcule lever/coucher Soleil et altitudes objets pour une nuit."""

    def __init__(self, latitude: float, longitude: float, elevation: float) -> None:
        self.location = EarthLocation(
            lat=latitude * u.deg,
            lon=longitude * u.deg,
            height=elevation * u.m,
        )

    def _sun_altitude_deg_local(self, t_local: datetime) -> float:
        t_utc = t_local.astimezone(pytz.UTC)
        t_ast = Time(t_utc)
        sun = get_sun(t_ast)
        frame = AltAz(obstime=t_ast, location=self.location)
        return float(sun.transform_to(frame).alt.deg)

    def get_sunrise_sunset(self, obs_date: datetime, timezone_str: str = "America/Santiago"):
        try:
            local_tz = pytz.timezone(timezone_str)
        except pytz.exceptions.UnknownTimeZoneError:
            lon = self.location.lon.deg
            local_tz = pytz.FixedOffset(int(lon / 15.0) * 60)

        if obs_date.tzinfo is None:
            obs_date_utc = pytz.UTC.localize(obs_date)
        else:
            obs_date_utc = obs_date.astimezone(pytz.UTC)

        obs_date_local = obs_date_utc.astimezone(local_tz)
        local_date = obs_date_local.date()
        local_midnight = local_tz.localize(datetime.combine(local_date, datetime.min.time()))
        next_date = local_date + timedelta(days=1)
        next_midnight = local_tz.localize(datetime.combine(next_date, datetime.min.time()))
        noon = local_tz.localize(datetime.combine(local_date, dt_time(12, 0, 0)))
        noon_next = noon + timedelta(days=1)

        sunset_time = None
        sunrise_time = None
        cur = noon
        prev_alt = None
        step = timedelta(minutes=1)
        while cur <= noon_next:
            alt = self._sun_altitude_deg_local(cur)
            if prev_alt is not None:
                if sunset_time is None and prev_alt > 0.0 and alt <= 0.0:
                    sunset_time = cur
                if sunset_time is not None and sunrise_time is None and prev_alt < 0.0 and alt >= 0.0:
                    sunrise_time = cur
                    break
            prev_alt = alt
            cur += step

        if sunset_time is None:
            sunset_time = local_midnight.replace(hour=18, minute=0, second=0, microsecond=0)
        if sunrise_time is None:
            sunrise_time = next_midnight.replace(hour=6, minute=0, second=0, microsecond=0)
        return sunset_time, sunrise_time, local_tz

    def get_astronomical_twilight_bounds(
        self, obs_date: datetime, timezone_str: str = "America/Santiago"
    ):
        thresh = EXO_ASTRO_SUN_ALT_DEG
        try:
            local_tz = pytz.timezone(timezone_str)
        except pytz.exceptions.UnknownTimeZoneError:
            lon = self.location.lon.deg
            local_tz = pytz.FixedOffset(int(lon / 15.0) * 60)

        if obs_date.tzinfo is None:
            obs_date_utc = pytz.UTC.localize(obs_date)
        else:
            obs_date_utc = obs_date.astimezone(pytz.UTC)

        obs_date_local = obs_date_utc.astimezone(local_tz)
        local_date = obs_date_local.date()
        next_date = local_date + timedelta(days=1)
        noon = local_tz.localize(datetime.combine(local_date, dt_time(12, 0, 0)))
        scan_end = noon + timedelta(hours=30)
        astro_dusk = None
        astro_dawn = None
        cur = noon
        prev_alt = None
        step = timedelta(minutes=1)
        while cur <= scan_end:
            alt = self._sun_altitude_deg_local(cur)
            if prev_alt is not None:
                if astro_dusk is None and prev_alt > thresh and alt <= thresh:
                    astro_dusk = cur
                if astro_dusk is not None and astro_dawn is None and prev_alt <= thresh and alt > thresh:
                    astro_dawn = cur
                    break
            prev_alt = alt
            cur += step

        if astro_dusk is None:
            astro_dusk = local_tz.localize(datetime.combine(local_date, dt_time(21, 0, 0)))
        if astro_dawn is None:
            astro_dawn = local_tz.localize(datetime.combine(next_date, dt_time(5, 0, 0)))
        return astro_dusk, astro_dawn, local_tz

    def altitude_curve(
        self,
        obj: EphemerisObject,
        start_time: datetime,
        end_time: datetime,
        step_minutes: int = 15,
    ) -> tuple[list[datetime], list[float]]:
        """Série (temps UTC, altitude °) pour le graphique."""
        coord = SkyCoord(ra=obj.ra * u.deg, dec=obj.dec * u.deg, frame="icrs")
        if start_time.tzinfo is None:
            start_time_tz = pytz.UTC.localize(start_time)
        else:
            start_time_tz = start_time.astimezone(pytz.UTC)
        if end_time.tzinfo is None:
            end_time_tz = pytz.UTC.localize(end_time)
        else:
            end_time_tz = end_time.astimezone(pytz.UTC)

        times: list[datetime] = []
        altitudes: list[float] = []
        current = start_time_tz
        while current <= end_time_tz:
            t_astro = Time(current)
            frame = AltAz(obstime=t_astro, location=self.location)
            altitudes.append(float(coord.transform_to(frame).alt.deg))
            times.append(current)
            current = current + timedelta(minutes=step_minutes)
        return times, altitudes

    def calculate_ephemeris(
        self,
        obj: EphemerisObject,
        obs_date: datetime,
        start_time: datetime,
        end_time: datetime,
    ) -> None:
        times, altitudes = self.altitude_curve(obj, start_time, end_time)
        if not altitudes:
            return
        max_idx = int(np.argmax(altitudes))
        obj.alt_max = float(altitudes[max_idx])
        obj.alt_max_time = times[max_idx]
        obj.transit_time = times[max_idx]
        for i, alt in enumerate(altitudes):
            if alt > 0:
                obj.rise_time = times[i]
                break
        for i in range(len(altitudes) - 1, -1, -1):
            if altitudes[i] > 0:
                obj.set_time = times[i]
                break
