import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.decorators import verified_required

from . import services
from .forms import DeleteTableForm, JoinCodeForm, TableNameForm
from .models import TableMember

logger = logging.getLogger(__name__)


def _member_or_404(request, table_id) -> TableMember:
    """Não vínculo = 404 (não revela a existência da mesa a quem não participa)."""
    member = services.get_active_member(request.user, table_id)
    if member is None:
        raise Http404
    return member


def _dm_or_403(request, table_id) -> TableMember:
    member = _member_or_404(request, table_id)
    try:
        return services.require_dm(member)
    except PermissionDenied:
        logger.warning(
            "Negado: usuário %s tentou ação de mestre na mesa %s", request.user.pk, table_id
        )
        raise


@login_required
def table_list(request):
    memberships = (
        TableMember.objects.select_related("table")
        .filter(user=request.user, status=TableMember.Status.ACTIVE)
        .order_by("-last_accessed_at")
    )
    return render(request, "tables/list.html", {"memberships": memberships})


@verified_required
def table_create(request):
    form = TableNameForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        table = services.create_table(request.user, form.cleaned_data["name"])
        messages.success(request, "Mesa criada. Você é o mestre!")
        return redirect("tables:detail", table_id=table.pk)
    return render(request, "tables/create.html", {"form": form})


@login_required
def table_detail(request, table_id):
    member = _member_or_404(request, table_id)
    services.touch_access(member)
    table = member.table
    members = table.members.select_related("user").order_by("role", "joined_at")
    context = {
        "member": member,
        "table": table,
        "active_members": [m for m in members if m.is_active],
        "player_count": services.active_player_count(table),
    }
    if member.is_dm:
        context["invite"] = services.active_invite(table)
        context["banned_members"] = [m for m in members if m.status == TableMember.Status.BANNED]
        context["rename_form"] = TableNameForm(initial={"name": table.name})
    return render(request, "tables/detail.html", context)


# --- Entrada por convite ---------------------------------------------------------------------


@verified_required
def join_by_code_form(request):
    form = JoinCodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        return redirect("tables:join", code=services.normalize_code(form.cleaned_data["code"]))
    return render(request, "tables/join_code.html", {"form": form})


@verified_required
def join_confirm(request, code):
    invite = services.find_invite(code)
    problem = services.invite_problem(invite)
    # Quem já participa vai direto para a mesa.
    if invite is not None:
        existing = services.get_active_member(request.user, invite.table_id)
        if existing is not None:
            return redirect("tables:detail", table_id=invite.table_id)
    if request.method == "POST":
        try:
            member, _created = services.join_with_code(request.user, code)
        except services.JoinError as exc:
            messages.error(request, str(exc))
            return redirect("tables:join-code")
        messages.success(request, f"Você entrou na mesa {member.table.name}.")
        return redirect("tables:detail", table_id=member.table_id)
    if problem:
        messages.error(request, services.JoinError.MESSAGES[problem])
        return redirect("tables:join-code")
    return render(request, "tables/join_confirm.html", {"invite": invite, "table": invite.table})


# --- Ações do mestre / participantes (todas POST) -------------------------------------------


@login_required
@require_POST
def table_rename(request, table_id):
    member = _dm_or_403(request, table_id)
    form = TableNameForm(request.POST)
    if form.is_valid():
        services.rename_table(member, form.cleaned_data["name"])
        messages.success(request, "Mesa renomeada.")
    else:
        messages.error(request, "Nome inválido (3 a 60 caracteres).")
    return redirect("tables:detail", table_id=table_id)


@login_required
def table_delete(request, table_id):
    member = _dm_or_403(request, table_id)
    form = DeleteTableForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.delete_table(member, form.cleaned_data["confirmation"])
        except ValueError as exc:
            form.add_error("confirmation", str(exc))
        else:
            messages.success(request, "Mesa encerrada.")
            return redirect("tables:list")
    return render(request, "tables/delete.html", {"table": member.table, "form": form})


@login_required
@require_POST
def invite_create(request, table_id):
    member = _dm_or_403(request, table_id)
    # Validade e limite de usos opcionais (RF-023); valores fora da lista usam o padrão
    validity = {"1": 1, "7": 7, "30": 30, "0": 0}.get(request.POST.get("validity_days", ""))
    uses = request.POST.get("max_uses", "")
    max_uses = int(uses) if uses.isdigit() and 1 <= int(uses) <= 50 else None
    services.create_invite(member, validity_days=validity, max_uses=max_uses)
    messages.success(request, "Novo convite gerado. O anterior foi revogado.")
    return redirect("tables:detail", table_id=table_id)


@login_required
@require_POST
def invite_revoke(request, table_id):
    member = _dm_or_403(request, table_id)
    services.revoke_invite(member)
    messages.success(request, "Convite revogado.")
    return redirect("tables:detail", table_id=table_id)


def _member_action(request, table_id, member_id, action, success_message):
    actor = _dm_or_403(request, table_id)
    try:
        action(actor, member_id)
    except TableMember.DoesNotExist:
        raise Http404 from None
    except PermissionDenied as exc:
        messages.error(request, str(exc))
        return redirect("tables:detail", table_id=table_id)
    messages.success(request, success_message)
    return redirect("tables:detail", table_id=table_id)


@login_required
@require_POST
def member_remove(request, table_id, member_id):
    return _member_action(
        request, table_id, member_id, services.remove_member, "Participante removido."
    )


@login_required
@require_POST
def member_ban(request, table_id, member_id):
    return _member_action(request, table_id, member_id, services.ban_member, "Participante banido.")


@login_required
@require_POST
def member_unban(request, table_id, member_id):
    return _member_action(
        request,
        table_id,
        member_id,
        services.unban_member,
        "Banimento desfeito. Ele precisa de um convite para voltar.",
    )


@login_required
@require_POST
def table_leave(request, table_id):
    member = _member_or_404(request, table_id)
    try:
        services.leave_table(member)
    except PermissionDenied as exc:
        messages.error(request, str(exc))
        return redirect("tables:detail", table_id=table_id)
    messages.success(request, "Você saiu da mesa.")
    return redirect("tables:list")
