# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Bookings can have a location

Revision ID: c8d4a1f6e302
Revises: d75a1801f803
Create Date: 2026-12-11 12:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c8d4a1f6e302'
down_revision = 'd75a1801f803'
branch_labels = None
depends_on = None


def upgrade():
    # Nullable: bookings made before this release have no location.
    with op.batch_alter_table('booking', schema=None) as batch_op:
        batch_op.add_column(sa.Column('location_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_booking_location_id'), ['location_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_booking_location_id_location'), 'location', ['location_id'], ['location_id'])


def downgrade():
    with op.batch_alter_table('booking', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_booking_location_id_location'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_booking_location_id'))
        batch_op.drop_column('location_id')