# weavemo-backend-mock/tests/test_d29_post_access.py
"""D29: post visibility and former-comment-owner deletion policy."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from services.post_access import require_post_access
from routers.comments_actions import delete_comment, update_comment, UpdateCommentRequest


class FakeQuery:
    def __init__(self, db, table):
        self.db, self.name = db, table
        self.filters = []
        self.action = 'select'
        self.payload = None

    def select(self, *_): return self
    def eq(self, key, value):
        self.filters.append((key, value))
        return self
    def neq(self, key, value):
        self.filters.append((key, ('!=', value)))
        return self
    def limit(self, *_): return self
    def or_(self, *_):
        self.filters.append(('__or_block__', True))
        return self
    def update(self, payload):
        self.action, self.payload = 'update', payload
        return self
    def execute(self):
        rows = self.db.rows[self.name]
        if any(key == '__or_block__' for key, _ in self.filters):
            ids = self.db.block_pair
            rows = [r for r in rows if ids and {r['blocker_id'], r['blocked_id']} == set(ids)]
        else:
            for key, value in self.filters:
                if isinstance(value, tuple) and value[0] == '!=':
                    rows = [r for r in rows if r.get(key) != value[1]]
                else:
                    rows = [r for r in rows if r.get(key) == value]
        if self.action == 'update':
            for row in rows:
                was_active = row.get('content') != '[deleted]'
                row.update(self.payload)

                # Simulate the D35 database comment-count trigger.
                if (
                    self.name == 'comments'
                    and was_active
                    and row.get('content') == '[deleted]'
                ):
                    for post in self.db.rows['posts']:
                        if post['id'] == row['post_id']:
                            post['comments_count'] = max(
                                0, post['comments_count'] - 1
                            )
        return SimpleNamespace(data=[dict(r) for r in rows])


class FakeDB:
    def __init__(self, visibility='friends', friend=False, blocked=False):
        self.rows = {
            'posts': [{'id': 10, 'user_id': 1, 'visibility': visibility, 'comments_count': 1}],
            'comments': [{'id': 20, 'post_id': 10, 'user_id': 2, 'content': 'hello'}],
            'friendships': [{'id': 1, 'user_low_id': 1, 'user_high_id': 2, 'status': 'accepted'}] if friend else [],
            'user_blocks': [{'id': 1, 'blocker_id': 1, 'blocked_id': 2}] if blocked else [],
        }
        self.block_pair = (1, 2)
    def table(self, name): return FakeQuery(self, name)


@pytest.mark.parametrize('visibility,friend,blocked,allowed', [
    ('public', False, False, True),
    ('friends', True, False, True),
    ('friends', False, False, False),
    ('friends', True, True, False),
    ('public', False, True, False),
    ('private', True, False, False),
    ('unknown', True, False, False),
])
def test_post_visibility(visibility, friend, blocked, allowed):
    db = FakeDB(visibility, friend, blocked)
    if allowed:
        assert require_post_access(db, 10, {'user_id': 2})['id'] == 10
    else:
        with pytest.raises(HTTPException) as exc:
            require_post_access(db, 10, {'user_id': 2})
        assert exc.value.status_code == 404


def test_author_can_access_private_post():
    assert require_post_access(FakeDB('private'), 10, {'user_id': 1})['id'] == 10


@pytest.mark.parametrize('friend,blocked', [(False, False), (False, True)])
def test_own_comment_delete_after_friendship_ends_or_block(friend, blocked):
    db = FakeDB(friend=friend, blocked=blocked)
    assert delete_comment(20, current_user={'user_id': 2}, supabase=db) == {'deleted': True}
    assert db.rows['comments'][0]['content'] == '[deleted]'
    assert db.rows['posts'][0]['comments_count'] == 0
    # Repeated deletion must not decrement twice.
    assert delete_comment(20, current_user={'user_id': 2}, supabase=db) == {'deleted': True}
    assert db.rows['posts'][0]['comments_count'] == 0


def test_other_user_cannot_delete_comment():
    db = FakeDB()
    with pytest.raises(HTTPException) as exc:
        delete_comment(20, current_user={'user_id': 3}, supabase=db)
    assert exc.value.status_code == 403


def test_comment_edit_requires_post_access():
    db = FakeDB(friend=False)
    with pytest.raises(HTTPException) as exc:
        update_comment(UpdateCommentRequest(content='changed'), comment_id=20,
                       current_user={'user_id': 2}, supabase=db)
    assert exc.value.status_code == 404
    assert db.rows['comments'][0]['content'] == 'hello'


def test_comment_edit_allowed_when_friend():
    db = FakeDB(friend=True)
    result = update_comment(UpdateCommentRequest(content='changed'), comment_id=20,
                            current_user={'user_id': 2}, supabase=db)
    assert result['content'] == 'changed'
