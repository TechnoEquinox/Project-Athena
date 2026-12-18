# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Mark clients taking part in the Laptop ConneCT program

Revision ID: b3f08d1c9a64
Revises: e5a91c3d7b20
Create Date: 2026-12-17 15:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b3f08d1c9a64'
down_revision = 'e5a91c3d7b20'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('client', schema=None) as batch_op:
        batch_op.add_column(sa.Column('laptop_connect', sa.Boolean(), server_default=sa.text('false'), nullable=False))
        batch_op.add_column(sa.Column('laptop_serial', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('laptop_intake_at', sa.DateTime(timezone=True), nullable=True))
        # The eligibility questions answered at intake. Only a participant's answers are kept.
        batch_op.add_column(sa.Column('laptop_age_18', sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column('laptop_library_card', sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column('laptop_assistance_program', sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column('laptop_no_home_device', sa.Boolean(), nullable=True))
        # A participant has a serial number, an intake date and all four eligibility answers marked yes.
        # Anyone else has none of these.
        batch_op.create_check_constraint(
            'laptop_fields_match',
            '(laptop_connect AND laptop_serial IS NOT NULL AND laptop_intake_at IS NOT NULL'
            ' AND laptop_age_18 AND laptop_library_card AND laptop_assistance_program AND laptop_no_home_device)'
            ' OR (NOT laptop_connect AND laptop_serial IS NULL AND laptop_intake_at IS NULL'
            ' AND laptop_age_18 IS NULL AND laptop_library_card IS NULL'
            ' AND laptop_assistance_program IS NULL AND laptop_no_home_device IS NULL)',
        )
    # One laptop belongs to one client at a time. Deleted clients do not hold on to their laptop.
    op.create_index(
        'uq_client_laptop_serial', 'client', [sa.text('upper(laptop_serial)')], unique=True,
        postgresql_where=sa.text('laptop_serial IS NOT NULL AND deleted_at IS NULL'),
    )


def downgrade():
    op.drop_index('uq_client_laptop_serial', table_name='client')
    with op.batch_alter_table('client', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('ck_client_laptop_fields_match'), type_='check')
        batch_op.drop_column('laptop_no_home_device')
        batch_op.drop_column('laptop_assistance_program')
        batch_op.drop_column('laptop_library_card')
        batch_op.drop_column('laptop_age_18')
        batch_op.drop_column('laptop_intake_at')
        batch_op.drop_column('laptop_serial')
        batch_op.drop_column('laptop_connect')