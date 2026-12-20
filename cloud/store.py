"""Session storage: DynamoDB in the cloud, an in-memory substitute with the same
conditional semantics for local tests.

One table, single-table design:

* ``pk=G#<game>, sk=S``        current state item: the encoded session document,
  revision, capability digest, mode, archive status, admission claim, pacing.
* ``pk=G#<game>, sk=H#<ply>``  one history entry per committed ply (append-only;
  never rewritten).
* ``pk=SLOT#<pool>, sk=<n>``   fixed admission lease slots, one item per slot.
* ``pk=RATE#<key>, sk=<window>`` abuse counters (expired by DynamoDB TTL; only
  counters use TTL, never sessions or history).

A sparse index (``gsi1pk``/``gsi1sk``) lists games needing background work:
``active`` (for inactivity expiry), ``archive`` (archive pending) and ``expiring``.
Every commit is conditional on the expected revision; nothing is held during a search.
"""

from __future__ import annotations

import gzip
import json
import random
import threading
from dataclasses import dataclass, field, replace
from typing import Any


class Conflict(Exception):
    """A conditional write failed: someone else changed the item first."""


@dataclass
class StateItem:
    game_id: str
    doc: dict  # cloud.codec.encode_game output
    revision: int
    token_digest: str
    mode: str
    status: str  # "active" | "over"
    archive: str  # "none" | "pending" | "archived"
    updated: float
    last_request: str | None = None
    next_ai_at: float = 0.0  # spectator pacing: earliest time of the next search
    ai_owner: str | None = None  # read-only here: set by claim_game, cleared by commit
    ai_until: float = 0.0
    expiring: bool = False
    # Online games: the host's seat (its key is ``token_digest``), the guest's key digest once
    # joined, the single-use invitation's digest and expiry, and a seat version that every
    # commit must match, so a concurrent join can never be overwritten.
    host_seat: str | None = None
    guest_digest: str | None = None
    invite_digest: str | None = None
    invite_exp: float = 0.0
    seats_v: int = 0
    # Online presence: when each seat last polled (Unix seconds). Written by the status route
    # with a separate UpdateItem; never part of a commit's conditions.
    seen_white: float = 0.0
    seen_black: float = 0.0


@dataclass(frozen=True)
class Claim:
    pool: str
    slot: int
    owner: str


def _index(item: StateItem) -> tuple[str | None, float]:
    if item.expiring:
        return "expiring", item.updated
    if item.archive == "pending":
        return "archive", item.updated
    if item.status == "active":
        return "active", item.updated
    return None, 0.0


def pack(value) -> bytes:
    return gzip.compress(json.dumps(value, separators=(",", ":"), sort_keys=True).encode(), mtime=0)


def unpack(blob: bytes):
    return json.loads(gzip.decompress(blob))


class MemoryStore:
    """In-process substitute implementing the same conditions as DynamoStore (tests, local runs)."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.states: dict[str, StateItem] = {}
        self.history: dict[str, dict[int, dict]] = {}
        self.slots: dict[tuple[str, int], tuple[str, float, str]] = {}
        self.rates: dict[tuple[str, int], int] = {}

    def create(self, item: StateItem) -> None:
        with self.lock:
            if item.game_id in self.states:
                raise Conflict("game exists")
            self.states[item.game_id] = replace(item, ai_owner=None, ai_until=0.0)
            self.history[item.game_id] = {}

    def load(self, game_id: str) -> tuple[StateItem, list[dict]] | None:
        with self.lock:
            item = self.states.get(game_id)
            if item is None:
                return None
            entries = self.history.get(game_id, {})
            return replace(item, doc=json.loads(json.dumps(item.doc))), [entries[k] for k in sorted(entries)]

    def commit(self, item: StateItem, expected_revision: int, entries: list[dict],
               ai_owner: str | None = None, slot: Claim | None = None) -> None:
        with self.lock:
            cur = self.states.get(item.game_id)
            if cur is None or cur.revision != expected_revision or cur.expiring:
                raise Conflict("revision changed")
            if cur.seats_v != item.seats_v:
                raise Conflict("seats changed")
            if ai_owner is not None and cur.ai_owner != ai_owner:
                raise Conflict("engine claim lost")
            if slot is not None and self.slots.get((slot.pool, slot.slot), (None,))[0] != slot.owner:
                raise Conflict("admission lease lost")
            plies = self.history[item.game_id]
            for entry in entries:
                if entry["ply"] in plies:
                    raise Conflict("history entry exists")
            for entry in entries:
                plies[entry["ply"]] = entry
            if slot is not None:
                self.slots.pop((slot.pool, slot.slot), None)
            self.states[item.game_id] = replace(item, ai_owner=None, ai_until=0.0, expiring=False)

    def peek(self, game_id: str) -> StateItem | None:
        """The state item alone (no history): authorization and status polling."""
        with self.lock:
            item = self.states.get(game_id)
            return None if item is None else replace(item, doc=json.loads(json.dumps(item.doc)))

    def touch(self, game_id: str, seat: str, now: float) -> None:
        """Record that ``seat`` ("white"/"black") polled at ``now``. Not activity: ``updated`` is unchanged."""
        with self.lock:
            cur = self.states.get(game_id)
            if cur is not None:
                self.states[game_id] = replace(cur, **{f"seen_{seat}": now})

    def join(self, game_id: str, invite_digest: str, guest_digest: str, now: float) -> None:
        """Redeem a single-use invitation: atomically records the guest's key digest."""
        with self.lock:
            cur = self.states.get(game_id)
            if (cur is None or cur.invite_digest is None or cur.invite_digest != invite_digest
                    or cur.invite_exp <= now or cur.guest_digest is not None or cur.status != "active"
                    or cur.expiring):
                raise Conflict("invitation not redeemable")
            self.states[game_id] = replace(cur, guest_digest=guest_digest, seats_v=cur.seats_v + 1, updated=now)

    def claim_game(self, game_id: str, expected_revision: int, owner: str, until: float, now: float) -> None:
        with self.lock:
            cur = self.states.get(game_id)
            if cur is None or cur.revision != expected_revision or cur.expiring:
                raise Conflict("revision changed")
            if cur.ai_owner is not None and cur.ai_until >= now:
                raise Conflict("another search holds this game")
            if cur.next_ai_at > now:
                raise Conflict("paced")
            self.states[game_id] = replace(cur, ai_owner=owner, ai_until=until)

    def release_game(self, game_id: str, owner: str) -> None:
        with self.lock:
            cur = self.states.get(game_id)
            if cur is not None and cur.ai_owner == owner:
                self.states[game_id] = replace(cur, ai_owner=None, ai_until=0.0)

    def claim_slot(self, pool: str, capacity: int, owner: str, until: float, now: float, game_id: str) -> Claim | None:
        with self.lock:
            for slot in random.sample(range(capacity), capacity):
                held = self.slots.get((pool, slot))
                if held is None or held[1] < now:
                    self.slots[(pool, slot)] = (owner, until, game_id)
                    return Claim(pool, slot, owner)
            return None

    def release_slot(self, claim: Claim) -> None:
        with self.lock:
            if self.slots.get((claim.pool, claim.slot), (None,))[0] == claim.owner:
                del self.slots[(claim.pool, claim.slot)]

    def hit(self, key: str, window: int, limit: int, expires: float) -> bool:
        with self.lock:
            n = self.rates.get((key, window), 0)
            if n >= limit:
                return False
            self.rates[(key, window)] = n + 1
            return True

    def set_archived(self, game_id: str, revision: int, key: str) -> None:
        with self.lock:
            cur = self.states.get(game_id)
            if cur is None or cur.revision != revision or cur.archive != "pending":
                raise Conflict("not pending")
            self.states[game_id] = replace(cur, archive="archived", doc={**cur.doc, "archive_key": key})

    def due(self, kind: str, before: float, limit: int) -> list[str]:
        with self.lock:
            rows = sorted((it.updated, gid) for gid, it in self.states.items()
                          if _index(it)[0] == kind and it.updated < before)
            return [gid for _, gid in rows[:limit]]

    def mark_expiring(self, game_id: str, revision: int) -> None:
        with self.lock:
            cur = self.states.get(game_id)
            if cur is None or cur.revision != revision or cur.status != "active" or cur.archive != "none":
                raise Conflict("changed")
            self.states[game_id] = replace(cur, expiring=True)

    def delete_game(self, game_id: str) -> None:
        with self.lock:
            cur = self.states.get(game_id)
            if cur is None:
                return
            if not cur.expiring:
                raise Conflict("not expiring")
            self.history.pop(game_id, None)
            del self.states[game_id]


@dataclass
class DynamoStore:
    """DynamoDB implementation (boto3 low-level client)."""

    table: str
    client: Any = field(default=None)

    def __post_init__(self) -> None:
        if self.client is None:
            import boto3
            from botocore.config import Config

            self.client = boto3.client("dynamodb", config=Config(retries={"max_attempts": 3, "mode": "standard"},
                                                                  connect_timeout=2, read_timeout=5))

    # --- encoding -------------------------------------------------------------------------
    @staticmethod
    def _key(game_id: str, sk: str = "S") -> dict:
        return {"pk": {"S": f"G#{game_id}"}, "sk": {"S": sk}}

    @staticmethod
    def _state_attrs(item: StateItem) -> dict:
        attrs = {
            **DynamoStore._key(item.game_id),
            "doc": {"B": pack(item.doc)},
            "rev": {"N": str(item.revision)},
            "token": {"S": item.token_digest},
            "mode": {"S": item.mode},
            "status": {"S": item.status},
            "archive": {"S": item.archive},
            "updated": {"N": repr(item.updated)},
            "next_ai_at": {"N": repr(item.next_ai_at)},
            "seats_v": {"N": str(item.seats_v)},
            "seen_white": {"N": repr(item.seen_white)},
            "seen_black": {"N": repr(item.seen_black)},
        }
        if item.last_request:
            attrs["last_req"] = {"S": item.last_request}
        if item.host_seat:
            attrs["host_seat"] = {"S": item.host_seat}
        if item.guest_digest:
            attrs["guest_digest"] = {"S": item.guest_digest}
        if item.invite_digest:
            attrs["invite_digest"] = {"S": item.invite_digest}
            attrs["invite_exp"] = {"N": repr(item.invite_exp)}
        index, sort = _index(item)
        if index:
            attrs["gsi1pk"] = {"S": index}
            attrs["gsi1sk"] = {"N": repr(sort)}
        return attrs

    @staticmethod
    def _state_item(attrs: dict) -> StateItem:
        return StateItem(
            game_id=attrs["pk"]["S"][2:],
            doc=unpack(attrs["doc"]["B"]),
            revision=int(attrs["rev"]["N"]),
            token_digest=attrs["token"]["S"],
            mode=attrs["mode"]["S"],
            status=attrs["status"]["S"],
            archive=attrs["archive"]["S"],
            updated=float(attrs["updated"]["N"]),
            last_request=attrs.get("last_req", {}).get("S"),
            next_ai_at=float(attrs.get("next_ai_at", {"N": "0"})["N"]),
            ai_owner=attrs.get("ai_owner", {}).get("S"),
            ai_until=float(attrs.get("ai_until", {"N": "0"})["N"]),
            expiring="expiring" in attrs,
            host_seat=attrs.get("host_seat", {}).get("S"),
            guest_digest=attrs.get("guest_digest", {}).get("S"),
            invite_digest=attrs.get("invite_digest", {}).get("S"),
            invite_exp=float(attrs.get("invite_exp", {"N": "0"})["N"]),
            seats_v=int(attrs.get("seats_v", {"N": "0"})["N"]),
            seen_white=float(attrs.get("seen_white", {"N": "0"})["N"]),
            seen_black=float(attrs.get("seen_black", {"N": "0"})["N"]),
        )

    def _failed(self, exc) -> bool:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code")
        return code in ("ConditionalCheckFailedException", "TransactionCanceledException")

    # --- sessions ------------------------------------------------------------------------
    def create(self, item: StateItem) -> None:
        try:
            self.client.put_item(TableName=self.table, Item=self._state_attrs(item),
                                 ConditionExpression="attribute_not_exists(pk)")
        except Exception as exc:
            if self._failed(exc):
                raise Conflict("game exists") from exc
            raise

    def peek(self, game_id: str) -> StateItem | None:
        got = self.client.get_item(TableName=self.table, Key=self._key(game_id), ConsistentRead=True)
        return self._state_item(got["Item"]) if "Item" in got else None

    def touch(self, game_id: str, seat: str, now: float) -> None:
        try:
            self.client.update_item(
                TableName=self.table, Key=self._key(game_id),
                UpdateExpression=f"SET seen_{seat} = :now", ConditionExpression="attribute_exists(pk)",
                ExpressionAttributeValues={":now": {"N": repr(now)}})
        except Exception as exc:
            if not self._failed(exc):
                raise

    def join(self, game_id: str, invite_digest: str, guest_digest: str, now: float) -> None:
        try:
            self.client.update_item(
                TableName=self.table, Key=self._key(game_id),
                UpdateExpression="SET guest_digest = :g, seats_v = seats_v + :one, updated = :now, gsi1sk = :now",
                ConditionExpression=("invite_digest = :i AND invite_exp > :now AND attribute_not_exists(guest_digest)"
                                     " AND #s = :active AND attribute_not_exists(expiring)"),
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":g": {"S": guest_digest}, ":i": {"S": invite_digest},
                                           ":one": {"N": "1"}, ":now": {"N": repr(now)}, ":active": {"S": "active"}})
        except Exception as exc:
            if self._failed(exc):
                raise Conflict("invitation not redeemable") from exc
            raise

    def load(self, game_id: str) -> tuple[StateItem, list[dict]] | None:
        got = self.client.get_item(TableName=self.table, Key=self._key(game_id), ConsistentRead=True)
        if "Item" not in got:
            return None
        item = self._state_item(got["Item"])
        entries: list[dict] = []
        kwargs = {"TableName": self.table, "ConsistentRead": True,
                  "KeyConditionExpression": "pk = :pk AND begins_with(sk, :h)",
                  "ExpressionAttributeValues": {":pk": {"S": f"G#{game_id}"}, ":h": {"S": "H#"}}}
        while True:
            page = self.client.query(**kwargs)
            entries.extend(unpack(row["entry"]["B"]) for row in page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return item, entries

    def commit(self, item: StateItem, expected_revision: int, entries: list[dict],
               ai_owner: str | None = None, slot: Claim | None = None) -> None:
        condition = ("rev = :expected AND attribute_not_exists(expiring)"
                     " AND (attribute_not_exists(seats_v) OR seats_v = :sv)")
        values = {":expected": {"N": str(expected_revision)}, ":sv": {"N": str(item.seats_v)}}
        if ai_owner is not None:
            condition += " AND ai_owner = :owner"
            values[":owner"] = {"S": ai_owner}
        ops = [{"Put": {"TableName": self.table, "Item": self._state_attrs(item),
                        "ConditionExpression": condition, "ExpressionAttributeValues": values}}]
        for entry in entries:
            ops.append({"Put": {"TableName": self.table,
                                "Item": {**self._key(item.game_id, f"H#{entry['ply']:06d}"), "entry": {"B": pack(entry)}},
                                "ConditionExpression": "attribute_not_exists(pk)"}})
        if slot is not None:
            ops.append({"Update": {"TableName": self.table,
                                   "Key": {"pk": {"S": f"SLOT#{slot.pool}"}, "sk": {"S": str(slot.slot)}},
                                   "UpdateExpression": "REMOVE #o, #u, #g",
                                   "ConditionExpression": "#o = :me",
                                   "ExpressionAttributeNames": {"#o": "owner", "#u": "until", "#g": "game"},
                                   "ExpressionAttributeValues": {":me": {"S": slot.owner}}}})
        try:
            if len(ops) == 1:
                put = ops[0]["Put"]
                self.client.put_item(**put)
            else:
                self.client.transact_write_items(TransactItems=ops)
        except Exception as exc:
            if self._failed(exc):
                raise Conflict("commit condition failed") from exc
            raise

    def claim_game(self, game_id: str, expected_revision: int, owner: str, until: float, now: float) -> None:
        try:
            self.client.update_item(
                TableName=self.table, Key=self._key(game_id),
                UpdateExpression="SET ai_owner = :owner, ai_until = :until",
                ConditionExpression=("rev = :rev AND attribute_not_exists(expiring) AND "
                                     "(attribute_not_exists(ai_owner) OR ai_until < :now) AND next_ai_at <= :now"),
                ExpressionAttributeValues={":owner": {"S": owner}, ":until": {"N": repr(until)},
                                           ":rev": {"N": str(expected_revision)}, ":now": {"N": repr(now)}})
        except Exception as exc:
            if self._failed(exc):
                raise Conflict("claim failed") from exc
            raise

    def release_game(self, game_id: str, owner: str) -> None:
        try:
            self.client.update_item(TableName=self.table, Key=self._key(game_id),
                                    UpdateExpression="REMOVE ai_owner, ai_until",
                                    ConditionExpression="ai_owner = :owner",
                                    ExpressionAttributeValues={":owner": {"S": owner}})
        except Exception as exc:
            if not self._failed(exc):
                raise

    # --- admission ------------------------------------------------------------------------
    def claim_slot(self, pool: str, capacity: int, owner: str, until: float, now: float, game_id: str) -> Claim | None:
        for slot in random.sample(range(capacity), capacity):
            try:
                self.client.update_item(
                    TableName=self.table, Key={"pk": {"S": f"SLOT#{pool}"}, "sk": {"S": str(slot)}},
                    UpdateExpression="SET #o = :me, #u = :until, #g = :game",
                    ConditionExpression="attribute_not_exists(#o) OR #u < :now",
                    ExpressionAttributeNames={"#o": "owner", "#u": "until", "#g": "game"},
                    ExpressionAttributeValues={":me": {"S": owner}, ":until": {"N": repr(until)},
                                               ":now": {"N": repr(now)}, ":game": {"S": game_id}})
                return Claim(pool, slot, owner)
            except Exception as exc:
                if not self._failed(exc):
                    raise
        return None

    def release_slot(self, claim: Claim) -> None:
        try:
            self.client.update_item(
                TableName=self.table, Key={"pk": {"S": f"SLOT#{claim.pool}"}, "sk": {"S": str(claim.slot)}},
                UpdateExpression="REMOVE #o, #u, #g", ConditionExpression="#o = :me",
                ExpressionAttributeNames={"#o": "owner", "#u": "until", "#g": "game"},
                ExpressionAttributeValues={":me": {"S": claim.owner}})
        except Exception as exc:
            if not self._failed(exc):
                raise

    def hit(self, key: str, window: int, limit: int, expires: float) -> bool:
        try:
            self.client.update_item(
                TableName=self.table, Key={"pk": {"S": f"RATE#{key}"}, "sk": {"S": str(window)}},
                UpdateExpression="ADD n :one SET #t = :ttl",
                ConditionExpression="attribute_not_exists(n) OR n < :limit",
                ExpressionAttributeNames={"#t": "ttl"},
                ExpressionAttributeValues={":one": {"N": "1"}, ":limit": {"N": str(limit)},
                                           ":ttl": {"N": str(int(expires))}})
            return True
        except Exception as exc:
            if self._failed(exc):
                return False
            raise

    # --- background work ------------------------------------------------------------------
    def set_archived(self, game_id: str, revision: int, key: str) -> None:
        try:
            self.client.update_item(
                TableName=self.table, Key=self._key(game_id),
                UpdateExpression="SET #a = :done, archive_key = :key REMOVE gsi1pk, gsi1sk",
                ConditionExpression="rev = :rev AND #a = :pending",
                ExpressionAttributeNames={"#a": "archive"},  # ARCHIVE is a DynamoDB reserved word
                ExpressionAttributeValues={":done": {"S": "archived"}, ":key": {"S": key},
                                           ":rev": {"N": str(revision)}, ":pending": {"S": "pending"}})
        except Exception as exc:
            if self._failed(exc):
                raise Conflict("not pending") from exc
            raise

    def due(self, kind: str, before: float, limit: int) -> list[str]:
        page = self.client.query(
            TableName=self.table, IndexName="gsi1", Limit=limit,
            KeyConditionExpression="gsi1pk = :k AND gsi1sk < :t",
            ExpressionAttributeValues={":k": {"S": kind}, ":t": {"N": repr(before)}})
        return [row["pk"]["S"][2:] for row in page.get("Items", [])]

    def mark_expiring(self, game_id: str, revision: int) -> None:
        try:
            self.client.update_item(
                TableName=self.table, Key=self._key(game_id),
                UpdateExpression="SET expiring = :t, gsi1pk = :e",
                ConditionExpression="rev = :rev AND #s = :active AND #a = :none",
                ExpressionAttributeNames={"#s": "status", "#a": "archive"},
                ExpressionAttributeValues={":t": {"BOOL": True}, ":e": {"S": "expiring"}, ":rev": {"N": str(revision)},
                                           ":active": {"S": "active"}, ":none": {"S": "none"}})
        except Exception as exc:
            if self._failed(exc):
                raise Conflict("changed") from exc
            raise

    def delete_game(self, game_id: str) -> None:
        """Delete an expiring game: history first, the state item last (so a crash leaves it findable)."""
        kwargs = {"TableName": self.table, "ConsistentRead": True, "ProjectionExpression": "pk, sk",
                  "KeyConditionExpression": "pk = :pk AND begins_with(sk, :h)",
                  "ExpressionAttributeValues": {":pk": {"S": f"G#{game_id}"}, ":h": {"S": "H#"}}}
        while True:
            page = self.client.query(**kwargs)
            keys = [{"pk": row["pk"], "sk": row["sk"]} for row in page.get("Items", [])]
            for i in range(0, len(keys), 25):
                request = {self.table: [{"DeleteRequest": {"Key": k}} for k in keys[i:i + 25]]}
                for _ in range(5):
                    left = self.client.batch_write_item(RequestItems=request).get("UnprocessedItems") or {}
                    if not left:
                        break
                    request = left
                else:
                    raise RuntimeError("history deletion did not finish; will retry")
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        try:
            self.client.delete_item(TableName=self.table, Key=self._key(game_id),
                                    ConditionExpression="attribute_exists(expiring)")
        except Exception as exc:
            if not self._failed(exc):
                raise
