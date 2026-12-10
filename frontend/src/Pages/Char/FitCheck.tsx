import { DoctrineCheck } from "../../Components/Skills/DoctrineCheck";
import { DoctrineSkillReqs } from "../../Components/Skills/DoctrineTypes";
import { ApiError } from "../../api/Api";
import { getFitCheck } from "../../api/character";
import { ChangeEvent, useState } from "react";
import { Form } from "react-bootstrap";
import Button from "react-bootstrap/Button";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router";
import { ErrorLoader, PanelLoader } from "../../Components/Loaders/loaders";

const CharacterFitCheck = () => {
  const { t } = useTranslation();
  const { characterID } = useParams();

  const [fit, setFit] = useState("");
  const { data, error, refetch, isFetching } = useQuery({
    queryKey: ["getFitCheck", fit, characterID],
    queryFn: () => getFitCheck(fit, characterID ? Number(characterID) : 0),
    enabled: false,
    retry: false,
    throwOnError: false, // shown below, so the fit box stays usable
  });
  const characters = Object.entries(data?.chars ?? {});

  function fitUpdate(event: ChangeEvent<HTMLTextAreaElement>) {
    setFit(event.target?.value);
  }

  function fetchUpdate() {
    refetch();
  }
  return (
    <>
      <h5 className="text-center">{t("Fitting to Check")}</h5>
      <div className="d-flex justify-content-center align-items-center flex-column">
        <div className="w-100 mb-3" style={{ maxWidth: "650px" }}>
          <Form.Control
            aria-label={t("Fitting to Check")}
            onChange={fitUpdate}
            as="textarea"
            rows={10}
            disabled={isFetching}
          />
          <Button className="w-100" onClick={fetchUpdate} disabled={!fit.trim() || isFetching}>
            {t("Check")}
          </Button>
        </div>
      </div>
      <h5 className="text-center">{t("Status Key")}</h5>
      <div className="d-flex justify-content-center align-items-center flex-column flex-wrap">
        <table className="table">
          <tbody>
            <tr className="row align-items-center">
              <td className="col align-items-center text-end">
                <DoctrineCheck
                  name={t("Passed")}
                  skill_reqs={{
                    _meta: {
                      total_sp: 100,
                      trained_sp: 100,
                      required_skills: { "Some Trained Skill": 5 },
                    },
                  }}
                  skill_list={{
                    "Some Trained Skill": { active_level: 5, trained_level: 5 },
                  }}
                />
              </td>
              <td className="col align-items-center">
                <p className="m-0">
                  {t("All Skills Trained")}
                  <br />
                  {t("Click to Show More")}
                </p>
              </td>
            </tr>
            <tr className="row align-items-center">
              <td className="col align-items-center text-end">
                <DoctrineCheck
                  name={t("Alpha Restricted")}
                  skill_reqs={{
                    _meta: {
                      total_sp: 100,
                      trained_sp: 100,
                    },
                    "Some Skill Trained But Limited": 5,
                  }}
                  skill_list={{
                    "Some Skill Trained But Limited": {
                      active_level: 4,
                      trained_level: 5,
                    },
                  }}
                />
              </td>
              <td className="col align-items-center">
                <p className="m-0 text-nowrap">
                  {t("Some Skills Restricted by Alpha State")}
                  <br />
                  {t("Click to Show More")}
                </p>
              </td>
            </tr>
            <tr className="row align-items-center">
              <td className="col align-items-center text-end">
                <DoctrineCheck
                  name={t("Failed")}
                  skill_reqs={{
                    _meta: {
                      total_sp: 100,
                      trained_sp: 30,
                    },
                    "Some Skill": 5,
                  }}
                  skill_list={{ "Some Skill": { active_level: 1, trained_level: 1 } }}
                />
              </td>
              <td className="col align-items-center">
                <p className="m-0 text-nowrap">
                  {t("Some Missing Skills")}
                  <br />
                  {t("Click to Show More")}
                  <br />
                  {t("Click Copy for easy import in game")}
                </p>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      {isFetching ? (
        <PanelLoader title={t("Checking EFT")} message={t("Please Wait")} />
      ) : error ? (
        <ErrorLoader
          title={t("Unable to check this fit")}
          message={
            error instanceof ApiError && typeof error.body === "string"
              ? error.body
              : error.message
          }
        />
      ) : data?.skills.length === 0 ? (
        <p className="text-center">{t("No skill requirements found for this fitting.")}</p>
      ) : data ? (
        <>
          <div className="row">
            <div className="col-sm-6 col-lg-4 col-xl-3">
              <div className="card text-nowrap m-1">
                <h5 className="card-header">{t("Required Skills")}</h5>
                <div className="card-body">
                  <table className="w-100">
                    <thead>
                      <tr>
                        <th>{t("Skill")}</th>
                        <th className="text-end">{t("Level")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.skills.map((skill) => (
                        <tr key={skill.s}>
                          <td>{skill.n}</td>
                          <td className="text-end">{skill.l}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
            <div className="col-sm-6 col-lg-8 col-xl-9">
              <div className="card m-1">
                <h5 className="card-header">{t("Character Checks")}</h5>
                <div className="d-flex justify-content-center align-items-center flex-wrap">
                  {characters.length === 0 && (
                    <p className="m-2">{t("No character skill data available.")}</p>
                  )}
                  {characters.map(([name, character]) => {
                    const reqs = character.doctrines.fit;
                    if (!reqs) return null;
                    return (
                      <DoctrineCheck
                        key={character.character_id}
                        name={name}
                        skill_reqs={reqs as DoctrineSkillReqs}
                        skill_list={character.skills}
                        queue={character.queue}
                      />
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
        </>
      ) : null}
    </>
  );
};

export default CharacterFitCheck;
