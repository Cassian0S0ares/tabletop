from django import forms


class TableNameForm(forms.Form):
    name = forms.CharField(label="Nome da mesa", min_length=3, max_length=60)

    def clean_name(self):
        return " ".join(self.cleaned_data["name"].split())


class JoinCodeForm(forms.Form):
    code = forms.CharField(label="Código do convite", max_length=20)


class DeleteTableForm(forms.Form):
    confirmation = forms.CharField(label="Digite o nome da mesa para confirmar", max_length=60)
