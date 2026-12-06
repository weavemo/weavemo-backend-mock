# tests/test_d34_post_media.py

from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image

from routers.post_media import get_post_image, upload_post_image
from routers.posts import delete_post
from dependencies.premium import require_premium
from services.post_image import prepare_post_image
from test_d29_post_access import FakeDB, FakeQuery


class FakeBucket:
    def __init__(self):
        self.downloads = 0

    def download(self, path):
        self.downloads += 1
        return b"test-image"


def make_db(visibility, friend=False, blocked=False):
    db = FakeDB(visibility, friend, blocked)
    db.rows["post_media"] = [{
        "id": 1,
        "post_id": 10,
        "storage_path": "10/test.webp",
        "mime_type": "image/webp",
    }]
    bucket = FakeBucket()
    db.storage = SimpleNamespace(from_=lambda name: bucket)
    return db, bucket


@pytest.mark.parametrize(
    "visibility,viewer,friend,blocked,allowed",
    [
        ("public", 2, False, False, True),
        ("public", 2, False, True, False),
        ("friends", 2, True, False, True),
        ("friends", 2, False, False, False),
        ("friends", 2, True, True, False),
        ("private", 2, True, False, False),
        ("private", 1, False, False, True),
        ("deleted", 1, False, False, False),
        ("deleted", 2, True, False, False),
        ("unknown", 1, False, False, False),
    ],
)
def test_media_access(
    visibility, viewer, friend, blocked, allowed
):
    db, bucket = make_db(visibility, friend, blocked)

    if allowed:
        response = get_post_image(
            10, current_user={"user_id": viewer}, supabase=db
        )
        assert response.status_code == 200
        assert response.body == b"test-image"
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert bucket.downloads == 1
    else:
        with pytest.raises(HTTPException) as exc:
            get_post_image(
                10, current_user={"user_id": viewer}, supabase=db
            )
        assert exc.value.status_code == 404
        assert bucket.downloads == 0


def test_visibility_change_revokes_access():
    db, bucket = make_db("public")
    user = {"user_id": 2}

    assert get_post_image(10, user, db).status_code == 200

    db.rows["posts"][0]["visibility"] = "private"

    with pytest.raises(HTTPException) as exc:
        get_post_image(10, user, db)

    assert exc.value.status_code == 404
    assert bucket.downloads == 1


def test_friendship_removal_revokes_access():
    db, bucket = make_db("friends", friend=True)
    user = {"user_id": 2}

    assert get_post_image(10, user, db).status_code == 200

    db.rows["friendships"].clear()

    with pytest.raises(HTTPException) as exc:
        get_post_image(10, user, db)

    assert exc.value.status_code == 404
    assert bucket.downloads == 1


def test_other_user_cannot_upload():
    db, _ = make_db("public")

    with pytest.raises(HTTPException) as exc:
        upload_post_image(
            10, None,
            current_user={"user_id": 2, "plan": "premium"},
            supabase=db,
        )

    assert exc.value.status_code == 403


def test_duplicate_upload_rejected():
    db, _ = make_db("public")

    with pytest.raises(HTTPException) as exc:
        upload_post_image(
            10, None,
            current_user={"user_id": 1, "plan": "premium"},
            supabase=db,
        )

    assert exc.value.status_code == 409


def test_other_user_cannot_delete():
    db, _ = make_db("public")

    with pytest.raises(HTTPException) as exc:
        delete_post(10, current_user={"user_id": 2}, supabase=db)

    assert exc.value.status_code == 403
    assert db.rows["posts"][0]["visibility"] == "public"


def test_free_user_cannot_upload():
    with pytest.raises(HTTPException) as exc:
        require_premium({"user_id": 1, "plan": "free"})

    assert exc.value.status_code == 403


@pytest.mark.parametrize(
    "data,status",
    [
        (b"", 400),
        (b"not an image", 400),
        (b"x" * (5 * 1024 * 1024 + 1), 413),
    ],
)
def test_invalid_image(data, status):
    with pytest.raises(HTTPException) as exc:
        prepare_post_image(data)

    assert exc.value.status_code == status


def test_image_resize_and_metadata_removal():
    source = BytesIO()

    with Image.new("RGB", (2000, 1000), "green") as image:
        exif = Image.Exif()
        exif[270] = "Private metadata"
        image.save(source, format="JPEG", exif=exif)

    result = prepare_post_image(source.getvalue())

    with Image.open(BytesIO(result)) as image:
        assert image.format == "WEBP"
        assert image.size == (1600, 800)
        assert not image.getexif()
        assert "exif" not in image.info

class CleanupQuery(FakeQuery):
    def delete(self):
        self.action = "delete"
        return self

    def execute(self):
        if self.action == "delete":
            rows = self.db.rows[self.name]
            matched = [
                row for row in rows
                if all(
                    row.get(key) == value
                    for key, value in self.filters
                )
            ]
            for row in matched:
                rows.remove(row)
            return SimpleNamespace(data=matched)

        return super().execute()


def make_cleanup_db():
    db, bucket = make_db("public")
    db.table = lambda name: CleanupQuery(db, name)

    bucket.files = {"10/test.webp"}
    bucket.fail_remove = False

    def remove(paths):
        if bucket.fail_remove:
            raise RuntimeError("Simulated storage failure")
        for path in paths:
            bucket.files.discard(path)

    bucket.remove = remove
    return db, bucket


def test_delete_removes_image_and_metadata():
    db, bucket = make_cleanup_db()

    assert delete_post(10, {"user_id": 1}, db) == {
        "deleted": True
    }

    assert db.rows["posts"][0]["visibility"] == "deleted"
    assert db.rows["post_media"] == []
    assert bucket.files == set()


def test_storage_failure_hides_post_and_allows_retry():
    db, bucket = make_cleanup_db()
    bucket.fail_remove = True

    with pytest.raises(HTTPException) as exc:
        delete_post(10, {"user_id": 1}, db)

    assert exc.value.status_code == 503
    assert db.rows["posts"][0]["visibility"] == "deleted"
    assert len(db.rows["post_media"]) == 1
    assert bucket.files == {"10/test.webp"}

    with pytest.raises(HTTPException) as exc:
        get_post_image(10, {"user_id": 1}, db)

    assert exc.value.status_code == 404
    assert bucket.downloads == 0

    bucket.fail_remove = False

    assert delete_post(10, {"user_id": 1}, db) == {
        "deleted": True
    }

    assert db.rows["post_media"] == []
    assert bucket.files == set()


def test_repeated_delete_is_safe():
    db, bucket = make_cleanup_db()

    for _ in range(2):
        assert delete_post(10, {"user_id": 1}, db) == {
            "deleted": True
        }

    assert db.rows["post_media"] == []
    assert bucket.files == set()