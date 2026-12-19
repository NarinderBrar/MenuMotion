"""The fixed local identity and self-declared reviewer setting; no sign-in."""

import logging
import os
import unicodedata
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger(__name__)
LOCAL_USER_ID = UUID("00000000-0000-4000-8000-000000000001")


class ReviewerSetting(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reviewer_name: Annotated[str, Field(min_length=1, max_length=120, strict=True)]

    @field_validator("reviewer_name", mode="before")
    @classmethod
    def single_line(cls, value: object) -> object:
        if isinstance(value, str) and any(unicodedata.category(char) == "Cc" for char in value):
            raise ValueError("Reviewer name must be a single line without control characters")
        return value


class LocalProfile(ReviewerSetting):
    user_id: UUID


class ProfileStore:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def load(self) -> LocalProfile:
        with psycopg.connect(self.database_url, connect_timeout=3) as connection:
            row = connection.execute(
                "SELECT user_id, reviewer_name FROM local_profile WHERE id = 1 AND user_id = %s",
                (LOCAL_USER_ID,),
            ).fetchone()
        return self.profile(row)

    def save(self, setting: ReviewerSetting) -> LocalProfile:
        with psycopg.connect(self.database_url, connect_timeout=3) as connection:
            row = connection.execute(
                "UPDATE local_profile SET reviewer_name = %s WHERE id = 1 AND user_id = %s "
                "RETURNING user_id, reviewer_name",
                (setting.reviewer_name, LOCAL_USER_ID),
            ).fetchone()
            return self.profile(row)

    @staticmethod
    def profile(row: tuple[object, ...] | None) -> LocalProfile:
        if row is None:
            raise RuntimeError("Local profile has not been seeded")
        return LocalProfile.model_validate({"user_id": row[0], "reviewer_name": row[1]})


def profile_store() -> ProfileStore:
    try:
        return ProfileStore(os.environ["DATABASE_URL"])
    except KeyError as exc:
        raise HTTPException(status_code=503, detail="Local profile is unavailable") from exc


ProfileStoreDep = Annotated[ProfileStore, Depends(profile_store)]


def current_local_profile(store: ProfileStoreDep) -> LocalProfile:
    try:
        return store.load()
    except (psycopg.Error, ValueError, RuntimeError) as exc:
        logger.exception("Local profile could not be loaded")
        raise HTTPException(status_code=503, detail="Local profile is unavailable") from exc


CurrentLocalProfile = Annotated[LocalProfile, Depends(current_local_profile)]
router = APIRouter(prefix="/v1/profile", tags=["Local profile"])


@router.get("")
def get_profile(profile: CurrentLocalProfile) -> LocalProfile:
    return profile


@router.put("")
def put_profile(setting: ReviewerSetting, store: ProfileStoreDep) -> LocalProfile:
    try:
        return store.save(setting)
    except (psycopg.Error, ValueError, RuntimeError) as exc:
        logger.exception("Local profile could not be saved")
        raise HTTPException(status_code=503, detail="Local profile is unavailable") from exc
