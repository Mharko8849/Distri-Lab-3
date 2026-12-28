"""Capa de cadena y consenso PoA para RíoAbierto (Rol 3)."""

from .canonical import canonical_bytes, canonical_hash, sha256_bytes, sha256_hex
from .consensus import ConsensusEngine
from .crypto import (
    derive_keypair,
    generate_keypair,
    public_key_from_private,
    sign_block_hash,
    sign_reading,
    verify_block_hash_signature,
    verify_reading_signature,
)
from .genesis import build_genesis, build_seeded_network_keys, validate_genesis_block
from .ledger import Ledger, is_better_chain
from .merkle import build_merkle_proof, compute_merkle_root, verify_merkle_proof
from .models import proposer_for, quorum_size, reading_id
from .storage import ChainStorage
from .validation_port import AcceptAllValidator, SpatialValidator, validate_flags_structure

__all__ = [
    "AcceptAllValidator",
    "ChainStorage",
    "ConsensusEngine",
    "Ledger",
    "SpatialValidator",
    "build_genesis",
    "build_merkle_proof",
    "build_seeded_network_keys",
    "canonical_bytes",
    "canonical_hash",
    "compute_merkle_root",
    "derive_keypair",
    "generate_keypair",
    "is_better_chain",
    "proposer_for",
    "public_key_from_private",
    "quorum_size",
    "reading_id",
    "sha256_bytes",
    "sha256_hex",
    "sign_block_hash",
    "sign_reading",
    "validate_flags_structure",
    "validate_genesis_block",
    "verify_block_hash_signature",
    "verify_merkle_proof",
    "verify_reading_signature",
]
