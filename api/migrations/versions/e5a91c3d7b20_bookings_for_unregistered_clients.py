# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Bookings can be made for someone who is not a client yet

Revision ID: e5a91c3d7b20
Revises: a7e2c5d91b34
Create Date: 2026-12-17 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e5a91c3d7b20'
down_revision = 'a7e2c5d91b34'
branch_labels = None
depends_on = None


def upgrade():
    # A booking with no client holds only a name, until the navigator creates the client record.
    with op.batch_alter_table('booking', schema=None) as batch_op:
        batch_op.alter_column('client_id', existing_type=sa.Integer(), nullable=True)
        batch_op.add_column(sa.Column('guest_first_name', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('guest_last_name', sa.Text(), nullable=True))
        batch_op.create_check_constraint(
            'guest_name_only_without_client',
            'client_id IS NULL OR (guest_first_name IS NULL AND guest_last_name IS NULL)',
        )


def downgrade():
    # Bookings that never got a client record cannot be kept without one.
    op.execute('DELETE FROM booking WHERE client_id IS NULL')
    with op.batch_alter_table('booking', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('ck_booking_guest_name_only_without_client'), type_='check')
        batch_op.drop_column('guest_last_name')
        batch_op.drop_column('guest_first_name')
        batch_op.alter_column('client_id', existing_type=sa.Integer(), nullable=False)